"""Registro dei comandi del bridge. Insieme chiuso: nessun codice arbitrario."""

COMMANDS = {}
META = {}


def command(name, long=False, ui=True):
    """long=True: eseguito come job (risposta immediata con job_id). ui=False: gira sul thread del socket."""

    def deco(fn):
        COMMANDS[name] = fn
        META[name] = {"long": long, "ui": ui}
        return fn

    return deco


class CommandError(Exception):
    """Errore atteso (parametri non validi, oggetto mancante): torna al client come `error`."""
