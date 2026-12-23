"""Límites de los procesos que abren archivos de video ajenos.

Este módulo se importa desde scripts que corren sueltos (``python archivo.py``),
por eso no depende del paquete ``backend``.
"""

from __future__ import annotations

import sys


def limit_process(*, cpu_seconds: int, file_bytes: int, memory_bytes: int) -> None:
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
    resource.setrlimit(resource.RLIMIT_FSIZE, (file_bytes, file_bytes))
    # macOS reserva cientos de GB de direcciones por proceso y rechaza un
    # RLIMIT_AS menor («current limit exceeds maximum limit»): el proceso moría
    # antes de abrir el video. Ahí quedan el tope de CPU, el de archivo y el
    # tiempo máximo que pone quien lo lanza.
    if sys.platform != "darwin":
        resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
