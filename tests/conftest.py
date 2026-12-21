import tkinter as tk

import pytest


@pytest.fixture(scope="session")
def tk_app():
    # Initialize Tcl once, as in the application, and isolate tests in child windows.
    app = tk.Tk()
    app.withdraw()
    yield app
    app.destroy()


@pytest.fixture
def root(tk_app):
    window = tk.Toplevel(tk_app)
    window.withdraw()
    yield window
    if window.winfo_exists():
        window.destroy()
