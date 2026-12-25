"""Le son du PC par son état réel (0.45) : niveau, coupé ou non, et « y a-t-il du son en ce moment ? ».

Interfaces Core Audio de Windows, par comtypes (déjà installé avec pywinauto) : pas de bibliothèque en plus.
Indisponible (autre système, pas de sortie audio) : `ouvrir()` renvoie None et les touches du clavier prennent le relais.
"""
from __future__ import annotations

import sys
from functools import lru_cache


@lru_cache(1)
def _interfaces() -> tuple:
    from ctypes import HRESULT, POINTER, c_float, c_int, c_uint, c_void_p
    from ctypes.wintypes import BOOL, DWORD

    from comtypes import COMMETHOD, GUID, IUnknown

    class Volume(IUnknown):
        _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        _methods_ = [                           # l'ordre est celui de Windows : ne rien retirer
            COMMETHOD([], HRESULT, "RegisterControlChangeNotify", (["in"], c_void_p, "n")),
            COMMETHOD([], HRESULT, "UnregisterControlChangeNotify", (["in"], c_void_p, "n")),
            COMMETHOD([], HRESULT, "GetChannelCount", (["out"], POINTER(c_uint), "n")),
            COMMETHOD([], HRESULT, "SetMasterVolumeLevel", (["in"], c_float, "db"), (["in"], c_void_p, "c")),
            COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar", (["in"], c_float, "v"), (["in"], c_void_p, "c")),
            COMMETHOD([], HRESULT, "GetMasterVolumeLevel", (["out"], POINTER(c_float), "db")),
            COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(c_float), "v")),
            COMMETHOD([], HRESULT, "SetChannelVolumeLevel", (["in"], c_uint, "i"), (["in"], c_float, "v"), (["in"], c_void_p, "c")),
            COMMETHOD([], HRESULT, "SetChannelVolumeLevelScalar", (["in"], c_uint, "i"), (["in"], c_float, "v"), (["in"], c_void_p, "c")),
            COMMETHOD([], HRESULT, "GetChannelVolumeLevel", (["in"], c_uint, "i"), (["out"], POINTER(c_float), "v")),
            COMMETHOD([], HRESULT, "GetChannelVolumeLevelScalar", (["in"], c_uint, "i"), (["out"], POINTER(c_float), "v")),
            COMMETHOD([], HRESULT, "SetMute", (["in"], BOOL, "m"), (["in"], c_void_p, "c")),
            COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(BOOL), "m"))]

    class Aiguille(IUnknown):
        _iid_ = GUID("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")
        _methods_ = [COMMETHOD([], HRESULT, "GetPeakValue", (["out"], POINTER(c_float), "v"))]

    class Appareil(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], DWORD, "ctx"),
                               (["in"], c_void_p, "p"), (["out"], POINTER(POINTER(IUnknown)), "o"))]

    class Enumerateur(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [
            COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_int, "f"), (["in"], DWORD, "m"), (["out"], POINTER(c_void_p), "d")),
            COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_int, "f"), (["in"], c_int, "r"),
                      (["out"], POINTER(POINTER(Appareil)), "d"))]
    return Volume, Aiguille, Enumerateur


class Sortie:
    def __init__(self) -> None:
        import ctypes

        import comtypes
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except OSError:
            pass                                    # fil déjà prêt, d'une autre façon
        Volume, Aiguille, Enumerateur = _interfaces()
        enum = comtypes.CoCreateInstance(comtypes.GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), Enumerateur,
                                         comtypes.CLSCTX_INPROC_SERVER)
        dev = enum.GetDefaultAudioEndpoint(0, 1)    # sortie, usage multimédia
        prendre = lambda cls: dev.Activate(ctypes.byref(cls._iid_), comtypes.CLSCTX_ALL, None).QueryInterface(cls)
        self.v = prendre(Volume)
        try:
            self.p = prendre(Aiguille)
        except Exception:                           # pilote audio sans mesure : volume et sourdine marchent quand même
            self.p = None

    def niveau(self, pct: int | None = None) -> int:
        if pct is not None:
            self.v.SetMasterVolumeLevelScalar(max(0, min(100, int(pct))) / 100, None)
        return round(self.v.GetMasterVolumeLevelScalar() * 100)

    def coupe(self, oui: bool | None = None) -> bool:
        if oui is not None:
            self.v.SetMute(bool(oui), None)
        return bool(self.v.GetMute())

    def pic(self) -> float:
        """Force du son qui sort à cet instant (0 = silence)."""
        return float(self.p.GetPeakValue())


def ouvrir():
    if sys.platform != "win32":
        return None
    try:
        return Sortie()
    except Exception as e:
        print(f"[son] état réel indisponible, je passe par les touches ({type(e).__name__}: {e})")
        return None
