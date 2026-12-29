import contextlib

UI = None

def live():
    return UI.working() if UI else contextlib.nullcontext()

def emit(kind, text):
    if UI:
        UI.add(kind, text)
    else:
        print(text)
