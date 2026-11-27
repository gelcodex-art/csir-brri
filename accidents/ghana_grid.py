"""
Ghana National Grid (feet) <-> GPS latitude/longitude (WGS 84).

Reports give the place as 64 X / 65 Y co-ordinates on the Ghana National Grid
(EPSG:2136): Transverse Mercator on the Accra datum (War Office ellipsoid), in
Gold Coast feet. The map and the district lookup work in latitude/longitude, so
the two are converted here (and the same way in picker.js for the page).

The Accra -> WGS 84 shift is EPSG's most accurate one for Ghana (about 6 m), the same
one pyproj/QGIS choose, so the numbers match what GIS software gives for EPSG:2136.
"""
import math

# Ghana National Grid, EPSG:2136
_A = 6378300.0                      # War Office ellipsoid
_F = 1 / 296.0
_LAT0 = math.radians(4 + 40 / 60)   # 4 deg 40' N
_LON0 = math.radians(-1.0)
_K0 = 0.99975
_FE = 900000.0                      # false easting, feet
_FOOT = 0.3047997101815088          # Gold Coast foot in metres
_SHIFT = (-170.0, 33.0, 326.0)      # Accra -> WGS 84, metres (EPSG:1571, "Accra to WGS 84 (4)")
_WGS_A, _WGS_F = 6378137.0, 1 / 298.257223563

_E2 = _F * (2 - _F)
_EP2 = _E2 / (1 - _E2)


def _to_xyz(lat, lon, a, f):
    e2 = f * (2 - f)
    n = a / math.sqrt(1 - e2 * math.sin(lat) ** 2)
    return (n * math.cos(lat) * math.cos(lon), n * math.cos(lat) * math.sin(lon),
            n * (1 - e2) * math.sin(lat))


def _from_xyz(x, y, z, a, f):
    e2 = f * (2 - f)
    lon = math.atan2(y, x)
    p = math.hypot(x, y)
    lat = math.atan2(z, p * (1 - e2))
    for _ in range(6):
        n = a / math.sqrt(1 - e2 * math.sin(lat) ** 2)
        lat = math.atan2(z + e2 * n * math.sin(lat), p)
    return lat, lon


def _meridian(phi):
    e2, e4, e6 = _E2, _E2 ** 2, _E2 ** 3
    return _A * ((1 - e2 / 4 - 3 * e4 / 64 - 5 * e6 / 256) * phi
                 - (3 * e2 / 8 + 3 * e4 / 32 + 45 * e6 / 1024) * math.sin(2 * phi)
                 + (15 * e4 / 256 + 45 * e6 / 1024) * math.sin(4 * phi)
                 - (35 * e6 / 3072) * math.sin(6 * phi))


_M0 = _meridian(_LAT0)


def to_grid(lat, lng):
    """GPS latitude/longitude (WGS 84, degrees) -> (X, Y) in feet on the Ghana National Grid."""
    x, y, z = _to_xyz(math.radians(lat), math.radians(lng), _WGS_A, _WGS_F)
    phi, lam = _from_xyz(x - _SHIFT[0], y - _SHIFT[1], z - _SHIFT[2], _A, _F)
    n = _A / math.sqrt(1 - _E2 * math.sin(phi) ** 2)
    t = math.tan(phi) ** 2
    c = _EP2 * math.cos(phi) ** 2
    a = (lam - _LON0) * math.cos(phi)
    east = _K0 * n * (a + (1 - t + c) * a ** 3 / 6
                      + (5 - 18 * t + t * t + 72 * c - 58 * _EP2) * a ** 5 / 120)
    north = _K0 * (_meridian(phi) - _M0 + n * math.tan(phi) * (
        a * a / 2 + (5 - t + 9 * c + 4 * c * c) * a ** 4 / 24
        + (61 - 58 * t + t * t + 600 * c - 330 * _EP2) * a ** 6 / 720))
    return east / _FOOT + _FE, north / _FOOT


def from_grid(x, y):
    """(X, Y) in feet on the Ghana National Grid -> GPS (latitude, longitude), WGS 84 degrees."""
    east, north = (x - _FE) * _FOOT, y * _FOOT
    m = _M0 + north / _K0
    mu = m / (_A * (1 - _E2 / 4 - 3 * _E2 ** 2 / 64 - 5 * _E2 ** 3 / 256))
    e1 = (1 - math.sqrt(1 - _E2)) / (1 + math.sqrt(1 - _E2))
    phi1 = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu)
            + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
            + (151 * e1 ** 3 / 96) * math.sin(6 * mu) + (1097 * e1 ** 4 / 512) * math.sin(8 * mu))
    s = math.sin(phi1)
    c1 = _EP2 * math.cos(phi1) ** 2
    t1 = math.tan(phi1) ** 2
    n1 = _A / math.sqrt(1 - _E2 * s * s)
    r1 = _A * (1 - _E2) / (1 - _E2 * s * s) ** 1.5
    d = east / (n1 * _K0)
    phi = phi1 - (n1 * math.tan(phi1) / r1) * (
        d * d / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 * c1 - 9 * _EP2) * d ** 4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1 * t1 - 252 * _EP2 - 3 * c1 * c1) * d ** 6 / 720)
    lam = _LON0 + (d - (1 + 2 * t1 + c1) * d ** 3 / 6
                   + (5 - 2 * c1 + 28 * t1 - 3 * c1 * c1 + 8 * _EP2 + 24 * t1 * t1) * d ** 5 / 120
                   ) / math.cos(phi1)
    gx, gy, gz = _to_xyz(phi, lam, _A, _F)
    lat, lng = _from_xyz(gx + _SHIFT[0], gy + _SHIFT[1], gz + _SHIFT[2], _WGS_A, _WGS_F)
    return math.degrees(lat), math.degrees(lng)


def parse(text):
    """A typed X or Y (e.g. "675 012" or "675,012.5") -> float, or None if it is not a number."""
    t = str(text or "").replace(",", "").replace(" ", "").strip()
    try:
        return float(t) if t else None
    except ValueError:
        return None
