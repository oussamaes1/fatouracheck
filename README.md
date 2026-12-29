# FatouraCheck

Checks Moroccan invoices for missing details and wrong numbers, and exports them as UBL 2.1 XML. In French, Arabic and English.

By **Oussama Essabti**.

![FatouraCheck finding mistakes in a sample invoice](docs/screenshot.png)

## Try it

```bash
git clone https://github.com/oussamaes1/fatouracheck.git
cd fatouracheck
docker build -t fatouracheck . && docker run -p 127.0.0.1:8000:8000 fatouracheck
```

Open http://localhost:8000 and choose **Try an example**. Without Docker (Python 3.10+):

```bash
pip install ".[web]"
fatouracheck serve
```

## What it checks

| Check | Basis |
|---|---|
| Seller's name, tax number (IF), business tax number (TP) | CGI art. 145-III |
| Client's name and address, and ICE when the client is a business | CGI art. 145-III |
| Seller's ICE | CGI art. 145-VIII |
| Date, invoice number, what was sold, quantity, price, separate VAT, payment method | CGI art. 145-III |
| Trade register number (RC) | Code de commerce art. 49 |
| ICE has 15 digits and a correct control key (mod 97) | ICE format |
| VAT rates of 20% and 10% since 1 January 2026, and a reason when there is no VAT | CGI art. 91-99 |
| Line totals, total before VAT, VAT for each rate, total with VAT | arithmetic |
| Repeated or missing invoice numbers, across several files | CGI art. 145-III |

Article 145 does not apply to auto-entrepreneurs, so they get a shorter list.

The rules are ordinary code, not AI: the same invoice always gives the same result.

## Command line

```bash
fatouracheck check invoice.pdf --lang fr
fatouracheck check january/*.json          # also checks the numbering
fatouracheck ubl invoice.json -o invoice.xml
```

`check` exits with 1 when an invoice has errors, so scripts can use it. See [`examples/`](examples) for the JSON format. The companies there are invented.

## Put it online

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/oussamaes1/fatouracheck)

`render.yaml` sets up a free Render service. Any host that runs Docker works too. The settings are environment variables:

| Variable | Meaning |
|---|---|
| `PORT` | Port to listen on, 8000 by default |
| `CONTACT` | Email address or https link for the page's contact link. Default: this repository's issues |
| `CLIENT_IP_HEADER` | Header in which your proxy puts the visitor's address, needed for the request limit. Set it only behind a proxy that always overwrites that header |

## Python

```python
from fatouracheck import Invoice, check, to_ubl

invoice = Invoice.model_validate_json(open("examples/bad.json", encoding="utf-8").read())
for problem in check(invoice, lang="fr"):
    print(problem.severity, problem.field, problem.message)
```

## API

`fatouracheck serve` also starts an API, documented at `/docs`: `POST /api/check`, `POST /api/read-pdf` and `POST /api/ubl`. Invoices are not stored. Each visitor can send 120 requests and 10 PDFs a minute, and a PDF that takes more than 20 seconds is refused. There is no login.

## Limits

- **It is not legal or tax advice.** The rules follow the 2026 tax code (CGI) as described in public guides. Have an accountant confirm them before you rely on them.
- **E-invoicing is not mandatory yet.** The 2027 finance law makes it optional at first and leaves the thresholds to a later regulation. Morocco has not published a technical format, so the XML is standard UBL 2.1 and will probably need changes. Nothing is sent to the tax office.
- **PDF reading is basic.** It reads French-language PDFs that contain text, with or without lines around the table, and suggests values for you to review. Scans, photos and Arabic PDFs are not supported.
- A correct ICE key means the number is well formed, not that the company exists.
- Credit notes, deposits and withholding tax are not supported.

## Development

```bash
pip install -e ".[dev]"
python scripts/get_ubl_schema.py   # official UBL 2.1 schema, for the export tests
pytest
```

## License

[MIT](LICENSE) © 2026 Oussama Essabti
