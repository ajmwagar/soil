# SPDX-License-Identifier: MIT OR Apache-2.0
"""Attach Jupyter Comm handling to a plain ``ipykernel.kernelbase.Kernel``.

ipykernel 7 installs comm_open/comm_msg/comm_close handlers in IPythonKernel,
not in the minimal Kernel base. Custom kernels that render ipywidgets still need
the same CommManager on the shell channel, otherwise browser parameter events
are logged as unknown message types and never reach Python.
"""
from __future__ import annotations


def ensure_comm(kernel) -> None:
    if getattr(kernel, "comm_manager", None) is not None:
        return
    try:
        # Importing ipkernel installs the process-wide comm.get_comm_manager
        # function; ipywidgets/anywidget constructors resolve the same manager.
        from ipykernel import ipkernel as _ipkernel  # noqa: F401
        from comm import get_comm_manager

        manager = get_comm_manager()
        kernel.comm_manager = manager
        for message_type in ("comm_open", "comm_msg", "comm_close"):
            kernel.shell_handlers[message_type] = getattr(manager, message_type)
    except Exception:
        # A missing optional widget stack must not prevent ordinary cells from
        # running; the caller will simply not offer Comm-driven controls.
        return
