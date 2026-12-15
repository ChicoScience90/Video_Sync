"""
Runtime hook: ajusta o caminho do Python.Runtime.dll para o pythonnet
funcionar corretamente quando o programa é executado de qualquer pasta.
"""
import os
import sys

# No programa empacotado, sys._MEIPASS aponta para a pasta _internal.
# O clr_loader precisa achar o Python.Runtime.dll nessa pasta.
if hasattr(sys, "_MEIPASS"):
    runtime_dir = os.path.join(sys._MEIPASS, "pythonnet", "runtime")
    os.environ.setdefault("PYTHONNET_RUNTIME", "netfx")
    # Garante que a DLL seja encontrada pelo clr_loader
    if os.path.isdir(runtime_dir):
        os.add_dll_directory(runtime_dir)
