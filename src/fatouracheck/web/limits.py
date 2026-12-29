"""Protection for a public server: a request limit per visitor, and PDFs read in a process that can be stopped."""
import multiprocessing
import os
import threading
import time
from collections import Counter

from ..models import Invoice
from ..pdf import UnreadablePdf, read_pdf

PDF_SECONDS = 20
PDF_MEMORY = 300 * 1024 * 1024
PDFS_AT_ONCE = 2


class Busy(RuntimeError):
    """Too many PDFs are being read at the moment."""


class RateLimit:
    """Counts requests per visitor and per minute, in memory: with several server processes, each has its own count."""

    def __init__(self, per_minute: int, clock=time.time):
        self.per_minute, self.clock = per_minute, clock
        self.minute, self.counts = None, Counter()

    def allows(self, visitor: str) -> bool:
        minute = int(self.clock() // 60)
        if minute != self.minute:
            self.minute, self.counts = minute, Counter()
        self.counts[visitor] += 1
        return self.counts[visitor] <= self.per_minute


def _read(data: bytes, answer) -> None:
    try:
        import resource  # not on Windows
        resource.setrlimit(resource.RLIMIT_AS, (PDF_MEMORY, PDF_MEMORY))
    except (ImportError, ValueError, OSError):
        pass
    try:
        answer.send((True, read_pdf(data).model_dump_json()))
    except UnreadablePdf as exc:
        answer.send((False, str(exc)))


# A fork server starts each process quickly, because pdfplumber is already loaded in it. Windows has only "spawn".
_processes = multiprocessing.get_context("spawn" if os.name == "nt" else "forkserver")
if os.name != "nt":
    _processes.set_forkserver_preload(["fatouracheck.web.limits"])
_places = threading.BoundedSemaphore(PDFS_AT_ONCE)


def read_pdf_safely(data: bytes, seconds: float = PDF_SECONDS, job=_read) -> Invoice:
    """read_pdf, stopped when a file takes too long or too much memory."""
    if not _places.acquire(timeout=5):
        raise Busy("The server is busy. Try again in a minute.")
    try:
        ours, theirs = _processes.Pipe(duplex=False)
        process = _processes.Process(target=job, args=(data, theirs), daemon=True)
        process.start()
        theirs.close()
        try:
            if not ours.poll(seconds):
                raise UnreadablePdf("This PDF takes too long to read.")
            good, answer = ours.recv()
        except EOFError:
            raise UnreadablePdf("This file could not be read as a PDF.") from None
        finally:
            process.kill()
            process.join()
            ours.close()
    finally:
        _places.release()
    if not good:
        raise UnreadablePdf(answer)
    return Invoice.model_validate_json(answer)
