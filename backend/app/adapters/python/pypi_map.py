"""Import name -> PyPI distribution, for the common cases where they differ."""

from __future__ import annotations

IMPORT_TO_PYPI: dict[str, str] = {
    "cv2": "opencv-python-headless",
    "sklearn": "scikit-learn",
    "mpl_toolkits": "matplotlib",
    "pylab": "matplotlib",
    "skimage": "scikit-image",
    "PIL": "Pillow",
    "yaml": "PyYAML",
    "bs4": "beautifulsoup4",
    "dotenv": "python-dotenv",
    "dateutil": "python-dateutil",
    "jwt": "PyJWT",
    "Crypto": "pycryptodome",
    "OpenSSL": "pyOpenSSL",
    "google.generativeai": "google-generativeai",
    "google.cloud": "google-cloud-core",
    "googleapiclient": "google-api-python-client",
    "telegram": "python-telegram-bot",
    "discord": "discord.py",
    "docx": "python-docx",
    "pptx": "python-pptx",
    "fitz": "PyMuPDF",
    "magic": "python-magic",
    "serial": "pyserial",
    "usb": "pyusb",
    "Levenshtein": "python-Levenshtein",
    "attr": "attrs",
    "zmq": "pyzmq",
    "git": "GitPython",
    "github": "PyGithub",
    "MySQLdb": "mysqlclient",
    "psycopg2": "psycopg2-binary",
    "tensorflow_hub": "tensorflow-hub",
    "sentence_transformers": "sentence-transformers",
    "lightgbm": "lightgbm",
    "xgboost": "xgboost",
    "catboost": "catboost",
    "torchvision": "torchvision",
    "speech_recognition": "SpeechRecognition",
    "multipart": "python-multipart",
    "websocket": "websocket-client",
    "socketio": "python-socketio",
    "pydantic_settings": "pydantic-settings",
    "IPython": "ipython",
}
# Imports that only make sense inside a notebook UI and should not become service deps.
NOTEBOOK_ONLY = {"IPython", "ipywidgets", "google.colab", "tqdm.notebook", "matplotlib_inline"}


def to_distribution(module: str) -> str | None:
    """Map an imported module to the PyPI package that provides it (None if not installable)."""
    parts = module.split(".")
    if module in NOTEBOOK_ONLY or parts[0] in NOTEBOOK_ONLY:
        return None
    for depth in range(len(parts), 0, -1):
        candidate = ".".join(parts[:depth])
        if candidate in NOTEBOOK_ONLY:
            return None
        if candidate in IMPORT_TO_PYPI:
            return IMPORT_TO_PYPI[candidate]
    if parts[0] == "google":  # namespace package: too ambiguous to guess
        return None
    return parts[0]
