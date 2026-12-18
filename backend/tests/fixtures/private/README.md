# Private fixture bundle (D20)

Real Itaú statements are committed only as `bundle.fpf`, an AES-256-GCM encrypted zip of
the documents plus a reviewed `expectations.json`. Nothing else in this folder is
committed (see `.gitignore`). Synthetic fixtures remain the acceptance standard; this
bundle is a regression check on real layouts.

## Key

`python -m tests.private_bundle keygen` (from `backend`) writes a random 32-byte key to
`~/.finnicky-local/private-fixtures.key`, or to the path in
`FINNICKY_PRIVATE_FIXTURES_KEY`. It refuses to overwrite an existing key. Back the key up
outside the repository, for example in a password manager. Without it the bundle is
unreadable; with it, every version ever committed is readable.

## Create or refresh the bundle

From `backend`, with the real PDFs and OFX files in a folder outside the repository:

```powershell
python -m tests.private_bundle baseline --source <folder> --output ..\data\private-expectations.json
# Review the expectations: compare amount_due_centavos with the printed bills and check
# every file status. The baseline records what the code does today, not what is correct.
python -m tests.private_bundle pack --source <folder> --expectations ..\data\private-expectations.json
python -m tests.private_bundle check
```

The default import order is OFX files first, then by file name; pass `--order` to change
it. Commands print counts only.

## Run the private test

```powershell
$env:FINNICKY_PRIVATE_TESTS = "1"; python -m pytest tests/test_private_fixtures.py
```

Without the opt-in, the bundle or a matching key, the test skips. It imports every document
through the upload API into a temporary database, checks the report identities (breakdowns
sum to spending, combined spending = card + bank, identical re-uploads are not imported
again) and compares the results with the expectations. Failures name the mismatched paths
and refer to documents by position, never by value or file name.

When an intended change alters the results, rerun `baseline`, review the differences, and
`pack` again.
