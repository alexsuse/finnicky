# Written into the Pyodide file system as a stand-in for `cryptography`, because importing
# cryptography.hazmat.primitives.ciphers from Pyodide 314.0.8 aborts the runtime (Rust panic,
# measured in Node 24). pdfminer.six imports it eagerly but only calls it for AES-encrypted
# PDFs; with this stub such a PDF fails loudly instead of being mis-parsed.
STUB_FILES = {
    "cryptography/__init__.py": "__version__ = '0+finnicky-spike-stub'\n",
    "cryptography/hazmat/__init__.py": "",
    "cryptography/hazmat/backends/__init__.py": "def default_backend():\n    return None\n",
    "cryptography/hazmat/primitives/__init__.py": "",
    "cryptography/hazmat/primitives/ciphers/__init__.py": (
        "class _Unavailable:\n"
        "    def __init__(self, *a, **k):\n"
        "        raise NotImplementedError('AES-encrypted PDFs are not supported in the spike')\n"
        "Cipher = _Unavailable\n"
        "class algorithms:\n    AES = _Unavailable\n"
        "class modes:\n    CBC = _Unavailable\n    ECB = _Unavailable\n"
    ),
}


def install_stub(root: str = "/home/pyodide/stubs") -> None:
    import os
    import sys

    for rel, text in STUB_FILES.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
    sys.path.insert(0, root)
