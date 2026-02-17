"""
Scraper para EPEN - Ente Provincial de Energia del Neuquen
Consulta de deuda por numero de Suministro/Contrato.
Resuelve el CAPTCHA automaticamente via CapSolver.

Uso:
    python epen_scraper.py                   (headless, automatico)
    python epen_scraper.py --no-headless     (abre navegador visible)
    python epen_scraper.py --json            (salida en formato JSON)
    python epen_scraper.py --csv salida.csv  (exporta CSV a archivo especifico)
"""

import time
import re
import json
import csv
import sys
import os
import base64
import requests
from datetime import datetime
from dataclasses import dataclass, field, asdict
from typing import List, Optional
from pathlib import Path

from dotenv import load_dotenv
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.options import Options
from selenium.common.exceptions import TimeoutException, NoSuchElementException

# ============================================================
# CONFIGURACION
# ============================================================
env_path = Path(__file__).parent / '.env'
load_dotenv(env_path)

URL = "https://servicios.epen.gov.ar/index.php?menu=deuda"
SUMINISTRO = "00120408"
CONTRATO = "04"
SUMINISTRO_COMPLETO = f"{SUMINISTRO}/{CONTRATO}"
MAX_CAPTCHA_INTENTOS = 5
CAPSOLVER_API_KEY = os.getenv("CAPSOLVER_API_KEY")

if not CAPSOLVER_API_KEY:
    print("ERROR: Falta CAPSOLVER_API_KEY en archivo .env")
    sys.exit(1)

# ============================================================
# MODELOS DE DATOS
# ============================================================
@dataclass
class DeudaItem:
    comprobante: str = ""
    tipo: str = ""
    periodo: str = ""
    fecha_vencimiento: str = ""
    importe: float = 0.0
    saldo: float = 0.0
    interes: float = 0.0
    total_con_interes: float = 0.0
    situacion: str = ""

    def to_dict(self):
        return asdict(self)


@dataclass
class CuentaEpen:
    suministro_contrato: str = ""
    fecha_consulta: str = ""
    titular: str = ""
    calculado_al: str = ""
    deudas: List[DeudaItem] = field(default_factory=list)
    total_importe: float = 0.0
    total_saldo: float = 0.0
    total_interes: float = 0.0
    total_general: float = 0.0
    mensaje: str = ""

    def to_dict(self):
        return {
            'suministro_contrato': self.suministro_contrato,
            'fecha_consulta': self.fecha_consulta,
            'titular': self.titular,
            'calculado_al': self.calculado_al,
            'deudas': [d.to_dict() for d in self.deudas],
            'total_importe': self.total_importe,
            'total_saldo': self.total_saldo,
            'total_interes': self.total_interes,
            'total_general': self.total_general,
            'mensaje': self.mensaje,
        }


# ============================================================
# UTILIDADES
# ============================================================
def timestamp() -> str:
    return datetime.now().strftime('%H:%M:%S')


def parsear_numero(texto: str) -> float:
    """Parsea numero en formato estandar (690200.62) o argentino (690.200,62)"""
    numeros = re.sub(r'[^\d,.]', '', texto.strip())
    if not numeros:
        return 0.0

    tiene_coma = ',' in numeros
    tiene_punto = '.' in numeros

    if tiene_coma and tiene_punto:
        numeros = numeros.replace('.', '').replace(',', '.')
    elif tiene_coma and not tiene_punto:
        numeros = numeros.replace(',', '.')
    elif tiene_punto and numeros.count('.') > 1:
        numeros = numeros.replace('.', '')

    try:
        return float(numeros)
    except ValueError:
        return 0.0


def fmt_ars(valor: float) -> str:
    """Formatea float a pesos argentinos: $ 1.234,56"""
    s = f"{valor:,.2f}"
    s = s.replace(',', 'X').replace('.', ',').replace('X', '.')
    return f"$ {s}"


# ============================================================
# DRIVER
# ============================================================
def crear_driver(headless: bool = True) -> webdriver.Chrome:
    options = Options()
    if headless:
        options.add_argument("--headless")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--window-size=1920,1080")
    options.add_argument("--disable-gpu")
    options.add_argument("--log-level=3")

    driver = webdriver.Chrome(options=options)
    driver.implicitly_wait(5)
    return driver


# ============================================================
# CAPTCHA VIA CAPSOLVER
# ============================================================
def resolver_captcha(driver: webdriver.Chrome) -> str:
    """Captura la imagen del CAPTCHA y la resuelve via CapSolver"""
    img_element = driver.find_element(By.ID, 'capt')
    img_png = img_element.screenshot_as_png
    img_b64 = base64.b64encode(img_png).decode('utf-8')

    payload = {
        "clientKey": CAPSOLVER_API_KEY,
        "task": {
            "type": "ImageToTextTask",
            "body": img_b64,
            "websiteURL": URL,
        }
    }

    try:
        resp = requests.post("https://api.capsolver.com/createTask", json=payload, timeout=30)
        data = resp.json()

        if data.get("errorId", 1) != 0:
            print(f"[{timestamp()}] ERROR CapSolver: {data.get('errorDescription', data)}")
            return ""

        texto = data.get("solution", {}).get("text", "")
        return texto.strip().lower()

    except Exception as e:
        print(f"[{timestamp()}] ERROR conectando a CapSolver: {e}")
        return ""


def recargar_captcha(driver: webdriver.Chrome):
    """Recarga la imagen del CAPTCHA"""
    driver.execute_script("""
        var aleatorio = Math.random();
        document.getElementById('capt').src =
            'captcha/CaptchaSecurityImages.php?width=150&height=35&characters=4&aleatorio=' + aleatorio;
    """)
    time.sleep(1.5)


# ============================================================
# FORMULARIO CON CAPTCHA AUTOMATICO
# ============================================================
def enviar_formulario(driver: webdriver.Chrome) -> bool:
    """Completa el formulario y resuelve el CAPTCHA automaticamente con reintentos"""
    print(f"[{timestamp()}] Accediendo a EPEN consulta de deuda...")
    driver.get(URL)

    wait = WebDriverWait(driver, 30)

    for intento in range(1, MAX_CAPTCHA_INTENTOS + 1):
        try:
            # Esperar campo de suministro
            campo_sumcto = wait.until(EC.presence_of_element_located((By.NAME, 'sumcto')))

            # Solo llenar en el primer intento o si se recargo la pagina
            if intento == 1:
                campo_sumcto.clear()
                campo_sumcto.send_keys(SUMINISTRO_COMPLETO)
                print(f"[{timestamp()}] Suministro/Contrato: {SUMINISTRO_COMPLETO}")

                # Marcar checkbox
                try:
                    checkbox = driver.find_element(By.ID, 'acepto')
                    if not checkbox.is_selected():
                        checkbox.click()
                    print(f"[{timestamp()}] Condiciones aceptadas")
                except NoSuchElementException:
                    pass

            # Resolver CAPTCHA con CapSolver
            captcha_text = resolver_captcha(driver)
            print(f"[{timestamp()}] Intento {intento}/{MAX_CAPTCHA_INTENTOS} - CAPTCHA detectado: '{captcha_text}'")

            # Verificar que tenga 4 caracteres
            if len(captcha_text) != 4:
                print(f"[{timestamp()}] OCR devolvio {len(captcha_text)} caracteres, recargando CAPTCHA...")
                recargar_captcha(driver)
                continue

            # Ingresar CAPTCHA
            campo_captcha = driver.find_element(By.NAME, 'security_code')
            campo_captcha.clear()
            campo_captcha.send_keys(captcha_text)

            # Click en enviar
            btn_enviar = driver.find_element(By.NAME, 'enviar')
            btn_enviar.click()

            # Esperar respuesta
            time.sleep(3)

            # Verificar si fue exitoso (el campo security_code desaparece)
            captcha_fields = driver.find_elements(By.NAME, 'security_code')
            if not captcha_fields:
                # El formulario fue enviado, verificar que hay resultados
                print(f"[{timestamp()}] CAPTCHA resuelto correctamente!")
                time.sleep(2)
                return True

            # Si todavia hay captcha, verificar si aparecio tabla de resultados
            tables = driver.find_elements(By.TAG_NAME, 'table')
            for table in tables:
                try:
                    ths = table.find_elements(By.TAG_NAME, 'th')
                    th_text = ' '.join([th.text.lower() for th in ths])
                    if 'comprobante' in th_text and 'vencimiento' in th_text:
                        print(f"[{timestamp()}] CAPTCHA resuelto - Tabla de resultados detectada!")
                        return True
                except Exception:
                    continue

            # CAPTCHA incorrecto - recargar y reintentar
            print(f"[{timestamp()}] CAPTCHA incorrecto, recargando...")
            recargar_captcha(driver)

        except TimeoutException:
            print(f"[{timestamp()}] Timeout en intento {intento}")
            if intento < MAX_CAPTCHA_INTENTOS:
                driver.get(URL)
                time.sleep(2)
        except Exception as e:
            print(f"[{timestamp()}] Error en intento {intento}: {e}")
            if intento < MAX_CAPTCHA_INTENTOS:
                driver.get(URL)
                time.sleep(2)

    print(f"[{timestamp()}] ERROR: No se pudo resolver el CAPTCHA en {MAX_CAPTCHA_INTENTOS} intentos")
    return False


# ============================================================
# EXTRACCION DE DATOS
# ============================================================
def extraer_datos(driver: webdriver.Chrome) -> CuentaEpen:
    """Extrae toda la informacion de la pagina de resultados"""
    cuenta = CuentaEpen(
        suministro_contrato=SUMINISTRO_COMPLETO,
        fecha_consulta=datetime.now().strftime('%d/%m/%Y %H:%M'),
    )

    try:
        guardar_debug(driver, "resultado_deuda.html")

        # Extraer titular (h3 con nombre del cliente)
        try:
            h3s = driver.find_elements(By.TAG_NAME, 'h3')
            for h3 in h3s:
                texto = h3.text.strip()
                if texto and 'importe' not in texto.lower() and 'generaci' not in texto.lower():
                    cuenta.titular = texto
                    break
        except Exception:
            pass

        # Extraer "Calculado al dia"
        try:
            badges = driver.find_elements(By.CSS_SELECTOR, '.badge.badge-info')
            for badge in badges:
                texto = badge.text.strip()
                if re.match(r'\d{2}/\d{2}/\d{4}', texto):
                    cuenta.calculado_al = texto
                    break
        except Exception:
            pass

        # Extraer total general del hidden field
        try:
            total_hidden = driver.find_element(By.NAME, 'total_todos')
            cuenta.total_general = parsear_numero(total_hidden.get_attribute('value'))
        except NoSuchElementException:
            pass

        # Verificar si no hay deuda
        body_text = driver.find_element(By.TAG_NAME, 'body').text.lower()
        if 'no registra deuda' in body_text or 'no posee deuda' in body_text:
            cuenta.mensaje = "No registra deuda"
            print(f"[{timestamp()}] {cuenta.mensaje}")
            return cuenta

        # Buscar la tabla de deuda
        tables = driver.find_elements(By.TAG_NAME, 'table')

        for table in tables:
            rows = table.find_elements(By.TAG_NAME, 'tr')
            if len(rows) < 2:
                continue

            header_cells = rows[0].find_elements(By.TAG_NAME, 'th')
            if not header_cells:
                continue

            headers = [h.text.strip().lower() for h in header_cells]

            if 'comprobante' not in ' '.join(headers):
                continue

            print(f"[{timestamp()}] Tabla de deuda encontrada con {len(rows)-1} filas")

            # Mapear columnas
            col = {}
            for idx, h in enumerate(headers):
                if 'comprobante' in h:
                    col['comprobante'] = idx
                elif h == 'tipo':
                    col['tipo'] = idx
                elif 'per' in h:
                    col['periodo'] = idx
                elif 'vencimiento' in h:
                    col['vencimiento'] = idx
                elif 'importe' in h:
                    col['importe'] = idx
                elif 'saldo' in h:
                    col['saldo'] = idx
                elif 'inter' in h:
                    col['interes'] = idx
                elif 'situaci' in h:
                    col['situacion'] = idx

            # Extraer filas de datos
            for row in rows[1:]:
                cells = row.find_elements(By.TAG_NAME, 'td')
                if not cells or len(cells) < len(headers) - 1:
                    continue

                cell_texts = [c.text.strip() for c in cells]

                item = DeudaItem()

                if 'comprobante' in col and col['comprobante'] < len(cell_texts):
                    item.comprobante = cell_texts[col['comprobante']]
                if 'tipo' in col and col['tipo'] < len(cell_texts):
                    item.tipo = cell_texts[col['tipo']]
                if 'periodo' in col and col['periodo'] < len(cell_texts):
                    item.periodo = cell_texts[col['periodo']]
                if 'vencimiento' in col and col['vencimiento'] < len(cell_texts):
                    item.fecha_vencimiento = cell_texts[col['vencimiento']]
                if 'importe' in col and col['importe'] < len(cell_texts):
                    item.importe = parsear_numero(cell_texts[col['importe']])
                if 'saldo' in col and col['saldo'] < len(cell_texts):
                    item.saldo = parsear_numero(cell_texts[col['saldo']])
                if 'interes' in col and col['interes'] < len(cell_texts):
                    item.interes = parsear_numero(cell_texts[col['interes']])
                if 'situacion' in col and col['situacion'] < len(cell_texts):
                    item.situacion = cell_texts[col['situacion']].strip()

                # Extraer total con interes del hidden field (vF_xxx)
                try:
                    for c in cells:
                        hidden = c.find_elements(By.CSS_SELECTOR, 'input[type="hidden"][name^="vF_"]')
                        if hidden:
                            item.total_con_interes = parsear_numero(hidden[0].get_attribute('value'))
                            break
                    else:
                        item.total_con_interes = item.saldo + item.interes
                except Exception:
                    item.total_con_interes = item.saldo + item.interes

                if item.comprobante or item.importe > 0:
                    cuenta.deudas.append(item)

            break

        # Calcular totales
        if cuenta.deudas:
            cuenta.total_importe = sum(d.importe for d in cuenta.deudas)
            cuenta.total_saldo = sum(d.saldo for d in cuenta.deudas)
            cuenta.total_interes = sum(d.interes for d in cuenta.deudas)
            if not cuenta.total_general:
                cuenta.total_general = sum(d.total_con_interes for d in cuenta.deudas)
            cuenta.mensaje = f"Se encontraron {len(cuenta.deudas)} comprobantes con deuda"
        else:
            cuenta.mensaje = "No se encontraron items de deuda"

    except Exception as e:
        print(f"[{timestamp()}] ERROR extrayendo datos: {e}")
        import traceback
        traceback.print_exc()
        cuenta.mensaje = f"Error: {e}"

    return cuenta


# ============================================================
# DEBUG
# ============================================================
def guardar_debug(driver: webdriver.Chrome, nombre: str):
    debug_dir = Path(__file__).parent / 'debug'
    debug_dir.mkdir(exist_ok=True)
    try:
        html = driver.page_source
        with open(debug_dir / nombre, 'w', encoding='utf-8') as f:
            f.write(html)
    except Exception:
        pass


# ============================================================
# REPORTE
# ============================================================
def imprimir_reporte(cuenta: CuentaEpen):
    ancho = 105
    print("\n" + "=" * ancho)
    print("                       REPORTE DE DEUDA - EPEN")
    print("                       Ente Provincial de Energia del Neuquen")
    print("=" * ancho)
    print(f"  Fecha del reporte:      {cuenta.fecha_consulta}")
    print(f"  Suministro/Contrato:    {cuenta.suministro_contrato}")
    if cuenta.titular:
        print(f"  Titular:                {cuenta.titular}")
    if cuenta.calculado_al:
        print(f"  Intereses al dia:       {cuenta.calculado_al}")

    print("\n" + "-" * ancho)
    print("  DETALLE DE DEUDA")
    print("-" * ancho)

    if cuenta.deudas:
        print(f"  {cuenta.mensaje}")
        print()
        print(f"  {'Comprobante':<14} {'Tipo':<10} {'Periodo':<10} {'Vencimiento':<13} "
              f"{'Importe':>14} {'Saldo':>14} {'Interes':>14} {'Situacion':<10}")
        print("  " + "-" * (ancho - 2))

        for d in cuenta.deudas:
            print(f"  {d.comprobante:<14} {d.tipo:<10} {d.periodo:<10} {d.fecha_vencimiento:<13} "
                  f"{fmt_ars(d.importe):>14} {fmt_ars(d.saldo):>14} {fmt_ars(d.interes):>14} {d.situacion:<10}")

        print("  " + "-" * (ancho - 2))
        print(f"  {'TOTALES':>47} "
              f"{fmt_ars(cuenta.total_importe):>14} {fmt_ars(cuenta.total_saldo):>14} {fmt_ars(cuenta.total_interes):>14}")

    else:
        if 'no registra' in cuenta.mensaje.lower() or 'no se encontraron' in cuenta.mensaje.lower():
            print("\n  [OK] CUENTA AL DIA - Sin deuda pendiente")
        else:
            print(f"  {cuenta.mensaje}")

    print("\n" + "=" * ancho)
    print("  RESUMEN")
    print("=" * ancho)
    print(f"  Suministro/Contrato:    {cuenta.suministro_contrato}")
    if cuenta.titular:
        print(f"  Titular:                {cuenta.titular}")
    print(f"  Comprobantes con deuda: {len(cuenta.deudas)}")
    print(f"  Total Importe:          {fmt_ars(cuenta.total_importe)}")
    print(f"  Total Saldo:            {fmt_ars(cuenta.total_saldo)}")
    print(f"  Total Interes:          {fmt_ars(cuenta.total_interes)}")
    print(f"  Total a Pagar:          {fmt_ars(cuenta.total_general)}")

    if cuenta.total_general > 0:
        print(f"\n  [!!] DEUDA TOTAL: {fmt_ars(cuenta.total_general)}")
    elif cuenta.total_saldo > 0:
        print(f"\n  [!!] DEUDA TOTAL: {fmt_ars(cuenta.total_saldo)}")
    else:
        print(f"\n  [OK] SIN DEUDA PENDIENTE")

    print("=" * ancho)


# ============================================================
# EXPORTAR CSV
# ============================================================
def exportar_csv(cuenta: CuentaEpen, archivo: str):
    ruta = Path(archivo)

    with open(ruta, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f, delimiter=';')

        w.writerow(['CONSULTA DE DEUDA EPEN'])
        w.writerow(['Campo', 'Valor'])
        w.writerow(['Fecha Consulta', cuenta.fecha_consulta])
        w.writerow(['Suministro/Contrato', cuenta.suministro_contrato])
        w.writerow(['Titular', cuenta.titular])
        w.writerow(['Intereses calculados al', cuenta.calculado_al])
        w.writerow([])

        w.writerow(['DETALLE DE DEUDA'])
        w.writerow([
            'Comprobante', 'Tipo', 'Periodo', 'Vencimiento',
            'Importe', 'Saldo', 'Interes', 'Total c/Interes', 'Situacion'
        ])
        for d in cuenta.deudas:
            w.writerow([
                d.comprobante, d.tipo, d.periodo, d.fecha_vencimiento,
                d.importe, d.saldo, d.interes, d.total_con_interes, d.situacion
            ])
        w.writerow([])
        w.writerow(['TOTALES', '', '', '',
                     cuenta.total_importe, cuenta.total_saldo,
                     cuenta.total_interes, cuenta.total_general])
        w.writerow(['Mensaje', cuenta.mensaje])

    print(f"[{timestamp()}] CSV exportado: {ruta.resolve()}")


# ============================================================
# MAIN
# ============================================================
def main():
    headless = '--no-headless' not in sys.argv
    output_json = '--json' in sys.argv

    csv_archivo = 'epen_deuda.csv'
    if '--csv' in sys.argv:
        idx = sys.argv.index('--csv')
        if idx + 1 < len(sys.argv) and not sys.argv[idx + 1].startswith('--'):
            csv_archivo = sys.argv[idx + 1]

    if not output_json:
        print("\n" + "=" * 70)
        print("       SCRAPER EPEN - CONSULTA DE DEUDA (AUTOMATICO)")
        print("=" * 70 + "\n")
        print(f"[{timestamp()}] Suministro/Contrato: {SUMINISTRO_COMPLETO}")
        print(f"[{timestamp()}] Modo: {'headless' if headless else 'visible'}")

    driver = None
    try:
        driver = crear_driver(headless=headless)

        if not enviar_formulario(driver):
            print("ERROR: No se pudieron obtener resultados")
            sys.exit(1)

        print(f"[{timestamp()}] Extrayendo datos...")

        cuenta = extraer_datos(driver)

        if output_json:
            print(json.dumps(cuenta.to_dict(), indent=2, ensure_ascii=False))
        else:
            imprimir_reporte(cuenta)

        exportar_csv(cuenta, csv_archivo)

    except Exception as e:
        print(f"ERROR: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
    finally:
        if driver:
            driver.quit()


if __name__ == "__main__":
    main()
