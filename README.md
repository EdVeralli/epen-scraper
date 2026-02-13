# EPEN Scraper - Consulta de Deuda

Scraper automático para consultar deuda en el sitio de **EPEN** (Ente Provincial de Energía del Neuquén).

Accede a `https://servicios.epen.gov.ar/index.php?menu=deuda`, resuelve el CAPTCHA automáticamente con OCR y extrae toda la información de deuda del suministro.

## Datos que extrae

- **Titular** del suministro
- **Tabla de deuda** con detalle por comprobante:
  - Comprobante, Tipo, Período, Vencimiento
  - Importe, Saldo, Interés, Total con interés
  - Situación (Intimada, etc.)
- **Totales**: importe, saldo, interés, total a pagar
- **Fecha de cálculo** de intereses

## Requisitos

- Python 3.10+
- Google Chrome instalado

## Instalación

```bash
pip install -r requirements.txt
```

## Uso

```bash
# Ejecución estándar (headless, automático)
python epen_scraper.py

# Con navegador visible (para debug)
python epen_scraper.py --no-headless

# Salida en JSON
python epen_scraper.py --json

# CSV con nombre personalizado
python epen_scraper.py --csv mi_reporte.csv
```

## Configuración

Editar las constantes al inicio de `epen_scraper.py`:

```python
SUMINISTRO = "00120408"
CONTRATO = "04"
```

## Salida

### Consola

```
=========================================================================================================
                       REPORTE DE DEUDA - EPEN
                       Ente Provincial de Energia del Neuquen
=========================================================================================================
  Fecha del reporte:      13/02/2026 14:54
  Suministro/Contrato:    00120408/04
  Titular:                ADISSI JOSE LUIS ERNENSTO
  Intereses al dia:       13/02/2026

---------------------------------------------------------------------------------------------------------
  DETALLE DE DEUDA
---------------------------------------------------------------------------------------------------------
  Comprobante    Tipo       Periodo    Vencimiento          Importe          Saldo        Interes Situacion
  -------------------------------------------------------------------------------------------------------
  LA-949596      Factura    10/2025    10/11/2025      $ 690.200,62   $ 690.200,62   $ 138.115,92 Intimada
  LA-958217      Factura    11/2025    10/12/2025      $ 739.757,11   $ 739.757,11    $ 91.972,48 Intimada
  ...

  [!!] DEUDA TOTAL: $ 3.083.753,67
```

### CSV

Se genera automáticamente como `epen_deuda.csv` (separador `;`, encoding UTF-8 BOM para Excel).

### JSON

Con `--json` devuelve un JSON estructurado con todos los datos.

## CAPTCHA

El CAPTCHA de 4 caracteres se resuelve automáticamente usando **ddddocr** (OCR basado en redes neuronales). Si falla, recarga la imagen y reintenta hasta 5 veces.
