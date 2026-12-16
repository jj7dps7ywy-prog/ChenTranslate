"""Copy one Windows Graphics Capture frame from a known HWND to the worker pipe."""

import contextlib
import ctypes as c
import struct
import sys
import time
import uuid
from ctypes import wintypes as w


PTR = c.c_void_p
HRESULT = c.c_int32
UINT = c.c_uint32
BGRA8 = 87  # DXGI_FORMAT_B8G8R8A8_UNORM


class Size(c.Structure):
    _fields_ = [("width", c.c_int32), ("height", c.c_int32)]


class Texture(c.Structure):
    _fields_ = [(field, UINT) for field in (
        "width", "height", "mip_levels", "array_size", "format", "sample_count",
        "sample_quality", "usage", "bind_flags", "cpu_access", "misc_flags",
    )]


class Mapping(c.Structure):
    _fields_ = [("pixels", PTR), ("row_pitch", UINT), ("depth_pitch", UINT)]


def bind(library, name, result, *parameters):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = parameters
    return function


def check(status, operation):
    if status < 0:
        raise OSError(f"{operation} returned 0x{status & 0xffffffff:08X}")


def guid(value):
    return (c.c_ubyte * 16).from_buffer_copy(uuid.UUID(value).bytes_le)


def method(instance, slot, result, *parameters):
    table = c.cast(instance, c.POINTER(c.POINTER(PTR))).contents
    return c.WINFUNCTYPE(result, PTR, *parameters)(table[slot])


def release(pointer):
    if pointer:
        method(pointer, 2, UINT)(pointer)


def query(instance, interface, *, optional=False):
    result = PTR()
    status = method(instance, 0, HRESULT, PTR, c.POINTER(PTR))(instance, guid(interface), c.byref(result))
    if status < 0 and optional:
        return None
    check(status, "QueryInterface")
    return result


@contextlib.contextmanager
def owned(pointer, *, close=False):
    try:
        yield pointer
    finally:
        if close:
            closable = query(pointer, "30D5A829-7FA4-4026-83BB-D75BAE4EA99E", optional=True)
            if closable:
                try:
                    method(closable, 6, HRESULT)(closable)
                finally:
                    release(closable)
        release(pointer)


def factory(combase, name, interface):
    handle = PTR()
    create = bind(combase, "WindowsCreateString", HRESULT, c.c_wchar_p, UINT, c.POINTER(PTR))
    activate = bind(combase, "RoGetActivationFactory", HRESULT, PTR, PTR, c.POINTER(PTR))
    delete = bind(combase, "WindowsDeleteString", HRESULT, PTR)
    check(create(name, len(name), c.byref(handle)), "WindowsCreateString")
    try:
        pointer = PTR()
        check(activate(handle, guid(interface), c.byref(pointer)), name)
        return pointer
    finally:
        delete(handle)


def create_item(combase, window):
    with owned(factory(combase, "Windows.Graphics.Capture.GraphicsCaptureItem",
                       "3628E81B-3CAC-4C60-B7F4-23CE0E0C3356")) as interop:
        pointer = PTR()
        create_for_window = method(interop, 3, HRESULT, PTR, PTR, c.POINTER(PTR))
        check(create_for_window(interop, window, guid("79C3F95B-31F7-4EC2-A464-632EF5D30760"),
                                c.byref(pointer)), "CreateForWindow")
        return pointer


def create_device(d3d):
    create = bind(d3d, "D3D11CreateDevice", HRESULT, PTR, UINT, PTR, UINT, PTR, UINT,
                  UINT, c.POINTER(PTR), PTR, c.POINTER(PTR))
    device, context = PTR(), PTR()
    status = create(None, 1, None, 32, None, 0, 7, c.byref(device), None, c.byref(context))
    if status < 0:
        status = create(None, 5, None, 32, None, 0, 7, c.byref(device), None, c.byref(context))
    check(status, "D3D11CreateDevice")
    return device, context


def wrap_device(d3d, device):
    bridge = bind(d3d, "CreateDirect3D11DeviceFromDXGIDevice", HRESULT, PTR, c.POINTER(PTR))
    with owned(query(device, "54EC77FA-1377-44E6-8C32-88FD5F44C84C")) as dxgi:
        wrapper = PTR()
        check(bridge(dxgi, c.byref(wrapper)), "CreateDirect3D11DeviceFromDXGIDevice")
        with owned(wrapper):
            return query(wrapper, "A37624AB-8D5F-4650-9D3E-9EAE3D9BC670")


def create_pool(combase, device, size):
    with owned(factory(combase, "Windows.Graphics.Capture.Direct3D11CaptureFramePool",
                       "589B103F-6BBC-5DF5-A991-02E28B3B66D5")) as statics:
        pool = PTR()
        create_free_threaded = method(statics, 6, HRESULT, PTR, UINT, UINT, Size, c.POINTER(PTR))
        check(create_free_threaded(statics, device, BGRA8, 1, size, c.byref(pool)), "CreateFreeThreaded")
        return pool


def read_pixels(frame, device, context, expected):
    surface = PTR()
    get_surface = method(frame, 6, HRESULT, c.POINTER(PTR))
    check(get_surface(frame, c.byref(surface)), "get_Surface")
    with owned(surface), owned(query(surface, "A9B3D012-3DF2-4EE3-B8D1-8695F457D3C1")) as access:
        texture = PTR()
        get_interface = method(access, 3, HRESULT, PTR, c.POINTER(PTR))
        check(get_interface(access, guid("6F15AAF2-D208-4E89-9AB4-489535D34F9C"),
                            c.byref(texture)), "GetInterface(ID3D11Texture2D)")
        with owned(texture):
            return read_texture(texture, device, context, expected)


def read_texture(texture, device, context, expected):
    desc = Texture()
    method(texture, 10, None, c.POINTER(Texture))(texture, c.byref(desc))
    if (desc.width, desc.height) != expected or desc.format != BGRA8:
        return None
    desc.usage, desc.bind_flags, desc.cpu_access, desc.misc_flags = 3, 0, 0x20000, 0
    staging = PTR()
    create_texture = method(device, 5, HRESULT, c.POINTER(Texture), PTR, c.POINTER(PTR))
    check(create_texture(device, c.byref(desc), None, c.byref(staging)), "CreateTexture2D")
    with owned(staging):
        method(context, 47, None, PTR, PTR)(context, staging, texture)
        mapped = Mapping()
        map_texture = method(context, 14, HRESULT, PTR, UINT, UINT, UINT, c.POINTER(Mapping))
        check(map_texture(context, staging, 0, 1, 0, c.byref(mapped)), "Map")
        try:
            width, height = expected
            row_bytes = width * 4
            if not mapped.pixels or mapped.row_pitch < row_bytes:
                return None
            rows = [c.string_at(mapped.pixels + row * mapped.row_pitch, row_bytes) for row in range(height)]
            blue, green, red = rows[0][:3]
            if all(row[0::4].count(blue) == width and row[1::4].count(green) == width and
                   row[2::4].count(red) == width for row in rows):
                return None
            return rows
        finally:
            method(context, 15, None, PTR, UINT)(context, staging, 0)


def capture(window, expected):
    kernel, combase, d3d = c.WinDLL("kernel32.dll"), c.WinDLL("combase.dll"), c.WinDLL("d3d11.dll")
    initialize = bind(combase, "RoInitialize", HRESULT, UINT)
    check(initialize(1), "RoInitialize")
    try:
        with contextlib.ExitStack() as resources:
            item = resources.enter_context(owned(create_item(combase, window)))
            size = Size()
            check(method(item, 7, HRESULT, c.POINTER(Size))(item, c.byref(size)), "get_Size")
            if (size.width, size.height) != expected:
                return None
            device, context = create_device(d3d)
            resources.enter_context(owned(device))
            resources.enter_context(owned(context))
            multithread = query(context, "9B7E4E00-342C-4106-A19F-4F2704F689F0", optional=True)
            if multithread:
                with owned(multithread):
                    method(multithread, 5, c.c_int, c.c_int)(multithread, 1)
            wrapped = resources.enter_context(owned(wrap_device(d3d, device)))
            pool = resources.enter_context(owned(create_pool(combase, wrapped, size), close=True))
            session = PTR()
            create_session = method(pool, 10, HRESULT, PTR, c.POINTER(PTR))
            check(create_session(pool, item, c.byref(session)), "CreateCaptureSession")
            resources.enter_context(owned(session, close=True))
            cursor = query(session, "2C39AE40-7D2E-5044-804E-8B6799D4CF9E", optional=True)
            if cursor:
                with owned(cursor):
                    method(cursor, 7, HRESULT, c.c_uint8)(cursor, 0)

            qpc, frequency = c.c_int64(), c.c_int64()
            kernel.QueryPerformanceFrequency(c.byref(frequency))
            kernel.QueryPerformanceCounter(c.byref(qpc))
            started = qpc.value * 10_000_000 // frequency.value
            check(method(session, 6, HRESULT)(session), "StartCapture")
            get_frame = method(pool, 7, HRESULT, c.POINTER(PTR))
            deadline = time.monotonic() + 0.95
            while time.monotonic() < deadline:
                frame = PTR()
                check(get_frame(pool, c.byref(frame)), "TryGetNextFrame")
                if frame:
                    with owned(frame, close=True):
                        timestamp = c.c_int64()
                        check(method(frame, 7, HRESULT, c.POINTER(c.c_int64))(frame, c.byref(timestamp)),
                              "get_SystemRelativeTime")
                        if timestamp.value >= started:
                            content = Size()
                            check(method(frame, 8, HRESULT, c.POINTER(Size))(frame, c.byref(content)), "get_ContentSize")
                            if (content.width, content.height) != expected:
                                return None
                            rows = read_pixels(frame, device, context, expected)
                            if rows:
                                return rows
                time.sleep(0.016)
    finally:
        combase.RoUninitialize()


def main(arguments):
    kernel = c.WinDLL("kernel32.dll")
    kernel.SetErrorMode(0x8003)
    disable_extensions = UINT(1)
    bind(kernel, "SetProcessMitigationPolicy", w.BOOL, c.c_int, PTR, c.c_size_t)(
        6, c.byref(disable_extensions), c.sizeof(disable_extensions))
    if len(arguments) != 5:
        return 1
    try:
        window, process, thread, width, height = map(int, arguments)
        if not (0 < width <= 8192 and 0 < height <= 8192 and width * height <= 8192 * 4096):
            return 1
        if sys.stdin.readline().strip() != "capture":
            return 1
        user32 = c.WinDLL("user32.dll")
        get_thread = bind(user32, "GetWindowThreadProcessId", UINT, PTR, c.POINTER(UINT))
        visible = bind(user32, "IsWindowVisible", w.BOOL, PTR)
        iconic = bind(user32, "IsIconic", w.BOOL, PTR)
        get_affinity = bind(user32, "GetWindowDisplayAffinity", w.BOOL, PTR, c.POINTER(UINT))

        def matches():
            owner, affinity = UINT(), UINT()
            return (get_thread(window, c.byref(owner)) == thread and owner.value == process and
                    visible(window) and not iconic(window) and
                    (not get_affinity(window, c.byref(affinity)) or affinity.value == 0))

        if not matches():
            return 1
        rows = capture(window, (width, height))
        if rows is None or not matches():
            return 1
        output = sys.stdout.buffer
        output.write(struct.pack("<ii", width, height))
        output.writelines(rows)
        output.flush()
        return 0
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
