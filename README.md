# ORCID publication list

This small program reads public works from ORCID and writes an ACS-like Markdown
publication list. By default, works without a DOI are discarded. Remaining works
are de-duplicated using DOI first and normalized title second. All publication
metadata comes from ORCID.

Generated documents are parsed and rendered with Mistune, producing consistent
CommonMark that remains suitable as Pandoc input.

Create `.credentials.json` containing `client_id` and `client_secret`, then run:

```sh
python3 -m pip install -r requirements.txt
python3 orcid_publications.py
```

There is no default ORCID.
The default output is `publications.md`.
Both can be changed:

```sh
python3 orcid_publications.py 0000-0002-1825-0097 -o other-publications.md
```

To include every ORCID work, including entries without a DOI, use:

```sh
python3 orcid_publications.py --keep-all
```
