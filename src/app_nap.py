"""Keep macOS's App Nap from slowing a long run in REgtk.

macOS naps an app whose windows are out of sight, behind another app's:
it runs at the lowest priority, on the slow cores. A run of BIG SLAVIC,
with another window in front, took four to five times as long. While a
run is held (hold, then release with what hold gave), the system is told
that it is work the user asked for, which is not napped: an activity of
NSProcessInfo (beginActivityWithOptions:reason:), reached through ctypes,
in Python itself, so that PyObjC is not needed. The computer may still
sleep. Elsewhere than macOS, or if any of it fails, nothing is done."""

import ctypes
import ctypes.util
import sys

# NSActivityUserInitiatedAllowingIdleSystemSleep
_USER_INITIATED = 0x00FFFFFF & ~(1 << 20)
_runtime = None


def _send(restype, receiver, selector, *args):
    """[receiver selector args] (objc_msgSend), cast to the types of the
    call, as arm64 needs."""
    objc, send = _runtime
    call = ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p,
                            *[type(a) for a in args])(send)
    return call(receiver, objc.sel_registerName(selector), *args)


def _process_info():
    global _runtime
    if _runtime is None:
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library('objc'))
        ctypes.cdll.LoadLibrary(ctypes.util.find_library('Foundation'))
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        _runtime = (objc, ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value)
    return _send(ctypes.c_void_p, _runtime[0].objc_getClass(b'NSProcessInfo'), b'processInfo')


def hold(reason):
    """Hold off App Nap, for reason (the system shows it); returns what
    release takes, or None if nothing was done."""
    if sys.platform != 'darwin':
        return None
    try:
        info = _process_info()
        text = _send(ctypes.c_void_p, _runtime[0].objc_getClass(b'NSString'),
                     b'stringWithUTF8String:', ctypes.c_char_p(reason.encode('utf-8')))
        activity = _send(ctypes.c_void_p, info, b'beginActivityWithOptions:reason:',
                         ctypes.c_uint64(_USER_INITIATED), ctypes.c_void_p(text))
        if not activity:
            return None
        _send(ctypes.c_void_p, activity, b'retain')   # it is the system's to free otherwise
        return activity
    except Exception:
        return None


def release(activity):
    """Let the app be napped again: activity is what hold gave (None: nothing to do)."""
    if not activity:
        return
    try:
        _send(None, _process_info(), b'endActivity:', ctypes.c_void_p(activity))
        _send(None, activity, b'release')
    except Exception:
        pass
