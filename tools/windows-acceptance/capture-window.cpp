// Read pixels from exactly one foreground HWND using Windows Graphics Capture.
// No screen/monitor capture fallback; raw BGRA goes only to stdout for the test driver.
#include <windows.h>
#include <d3d11.h>
#include <dxgi.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <cstdio>
#include <cstdlib>
#include <fcntl.h>
#include <io.h>
#include <vector>
#include <cstring>
#include <cstdint>

using namespace winrt;
using namespace winrt::Windows::Graphics::Capture;
using namespace winrt::Windows::Graphics::DirectX;
using namespace winrt::Windows::Graphics::DirectX::Direct3D11;

int wmain(int argc, wchar_t** argv) {
    if (argc != 4) return 2;
    HWND hwnd = reinterpret_cast<HWND>(wcstoull(argv[1], nullptr, 10));
    HWND active = reinterpret_cast<HWND>(wcstoull(argv[3], nullptr, 10));
    DWORD owner = 0, activeOwner = 0;
    GetWindowThreadProcessId(hwnd, &owner);
    GetWindowThreadProcessId(active, &activeOwner);
    if (!owner || owner != wcstoul(argv[2], nullptr, 10)
        || activeOwner != owner || !IsWindowVisible(hwnd) || GetForegroundWindow() != active) return 3;
    try {
        init_apartment(apartment_type::multi_threaded);
        if (!GraphicsCaptureSession::IsSupported()) return 4;
        com_ptr<ID3D11Device> device;
        com_ptr<ID3D11DeviceContext> context;
        auto create = [&](D3D_DRIVER_TYPE driver) {
            return D3D11CreateDevice(nullptr, driver, nullptr, D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                nullptr, 0, D3D11_SDK_VERSION, device.put(), nullptr, context.put());
        };
        if (FAILED(create(D3D_DRIVER_TYPE_HARDWARE))) { check_hresult(create(D3D_DRIVER_TYPE_WARP)); }
        com_ptr<IInspectable> wrapper;
        check_hresult(CreateDirect3D11DeviceFromDXGIDevice(device.as<IDXGIDevice>().get(), wrapper.put()));
        auto factory = get_activation_factory<GraphicsCaptureItem, IGraphicsCaptureItemInterop>();
        GraphicsCaptureItem item{nullptr};
        check_hresult(factory->CreateForWindow(hwnd, guid_of<GraphicsCaptureItem>(), put_abi(item)));
        auto size = item.Size();
        if (size.Width < 32 || size.Height < 24 || size.Width > 8192 || size.Height > 8192) return 5;
        auto pool = Direct3D11CaptureFramePool::CreateFreeThreaded(wrapper.as<IDirect3DDevice>(),
            DirectXPixelFormat::B8G8R8A8UIntNormalized, 2, size);
        auto session = pool.CreateCaptureSession(item);
        session.IsCursorCaptureEnabled(false);
        session.StartCapture();
        Direct3D11CaptureFrame frame{nullptr};
        for (int i = 0; i < 100 && !frame; ++i) {
            Sleep(40);
            frame = pool.TryGetNextFrame();
        }
        if (!frame || GetForegroundWindow() != active) return 6;
        auto actual = frame.ContentSize();
        if (actual.Width != size.Width || actual.Height != size.Height) return 7;
        using SurfaceAccess = ::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess;
        auto access = frame.Surface().as<SurfaceAccess>();
        com_ptr<ID3D11Texture2D> texture;
        check_hresult(access->GetInterface(__uuidof(ID3D11Texture2D), texture.put_void()));
        D3D11_TEXTURE2D_DESC desc{};
        texture->GetDesc(&desc);
        if (desc.Width != static_cast<UINT>(actual.Width) || desc.Height != static_cast<UINT>(actual.Height)) return 8;
        desc.BindFlags = 0; desc.MiscFlags = 0;
        desc.Usage = D3D11_USAGE_STAGING; desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        com_ptr<ID3D11Texture2D> staging;
        check_hresult(device->CreateTexture2D(&desc, nullptr, staging.put()));
        context->CopyResource(staging.get(), texture.get());
        D3D11_MAPPED_SUBRESOURCE map{};
        check_hresult(context->Map(staging.get(), 0, D3D11_MAP_READ, 0, &map));
        const size_t stride = static_cast<size_t>(desc.Width) * 4;
        std::vector<uint8_t> pixels(stride * desc.Height);
        for (unsigned y = 0; y < desc.Height; ++y)
            std::memcpy(pixels.data() + y * stride, static_cast<const uint8_t*>(map.pData) + y * map.RowPitch, stride);
        context->Unmap(staging.get(), 0);
        frame.Close(); session.Close(); pool.Close();
        if (GetForegroundWindow() != active) return 9;
        _setmode(_fileno(stdout), _O_BINARY);
        const uint32_t header[]{desc.Width, desc.Height};
        if (fwrite(header, sizeof(header), 1, stdout) != 1 ||
            fwrite(pixels.data(), pixels.size(), 1, stdout) != 1) return 10;
        return 0;
    } catch (...) { return 11; }
}
