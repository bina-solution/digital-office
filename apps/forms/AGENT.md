# Operating «טפסים ללקוחות» (the `forms` app)

Forms the business's customers fill in themselves, at a public link with no sign-in: a customer
form, a guarantee letter, an onboarding sheet. Each form is one self-contained HTML file whose own
script does the work in the CUSTOMER's browser (filling, signing, making the PDF) — so it runs on an
iPhone, where an HTML file saved on the phone never runs (it only opens as a preview).

- Served by Caddy as static files from the volume `forms_data`, at
  `https://forms.<office domain>/<file>`. There is no directory listing: a form is reached only by
  its exact address. The server holds no data; nothing a customer types reaches the office.
- The forms are the office's DATA, not this repository's: put one in with
  `./scripts/dc cp <file.html> forms:/srv/<name>.html`, list them with
  `./scripts/dc exec forms ls -la /srv`, remove one with `./scripts/dc exec forms rm /srv/<name>.html`.
  Use a short ASCII name — it is the link sent to customers.
- Public means public: never put a file here that holds a customer's details, a price list or
  anything internal. Only blank forms.
