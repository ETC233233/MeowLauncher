// Capture a sustained sequence from exactly the accepted launcher's foreground HWND.
 // No monitor/desktop/remote feed/audio/cursor capture; output is a BGRA pipe for FFmpeg.
 // Repeated real compositor frames hold static moments at the requested frame cadence.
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
#include <algorithm>
#include <chrono>
#include <thread>

using namespace winrt;
using namespace winrt::Windows::Graphics::Capture;
using namespace winrt::Windows::Graphics::DirectX;
using namespace winrt::Windows::Graphics::DirectX::Direct3D11;

int wmain(int argc, wchar_t** argv) {
    if (argc != 6) return 2;
    HWND hwnd = reinterpret_cast<HWND>(wcstoull(argv[1], nullptr, 10));
    HWND active = reinterpret_cast<HWND>(wcstoull(argv[3], nullptr, 10));
    const unsigned fps = wcstoul(argv[4], nullptr, 10);
    const unsigned seconds = wcstoul(argv[5], nullptr, 10);
    if (fps != 24 || seconds < 2 || seconds > 12) return 2;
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
        if (size.Width < 320 || size.Height < 240 || size.Width > 4096 || size.Height > 4096) return 5;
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
        const size_t stride = static_cast<size_t>(actual.Width) * 4;
        std::vector<uint8_t> pixels(stride * actual.Height);
        com_ptr<ID3D11Texture2D> staging;
        auto update = [&](Direct3D11CaptureFrame const& current) {
            auto extent = current.ContentSize();
            if (extent.Width != actual.Width || extent.Height != actual.Height) return false;
            auto access = current.Surface().as<SurfaceAccess>();
            com_ptr<ID3D11Texture2D> texture;
            check_hresult(access->GetInterface(__uuidof(ID3D11Texture2D), texture.put_void()));
            D3D11_TEXTURE2D_DESC desc{};
            texture->GetDesc(&desc);
            if (desc.Width != static_cast<UINT>(actual.Width) || desc.Height != static_cast<UINT>(actual.Height)) return false;
            if (!staging) {
                desc.BindFlags = 0; desc.MiscFlags = 0;
                desc.Usage = D3D11_USAGE_STAGING; desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
                check_hresult(device->CreateTexture2D(&desc, nullptr, staging.put()));
            }
            context->CopyResource(staging.get(), texture.get());
            D3D11_MAPPED_SUBRESOURCE map{};
            check_hresult(context->Map(staging.get(), 0, D3D11_MAP_READ, 0, &map));
            for (unsigned y = 0; y < static_cast<unsigned>(actual.Height); ++y)
                std::memcpy(pixels.data() + y * stride, static_cast<const uint8_t*>(map.pData) + y * map.RowPitch, stride);
            context->Unmap(staging.get(), 0);
            return true;
        };
        if (!update(frame)) return 8;
        frame.Close(); frame = nullptr;
        _setmode(_fileno(stdout), _O_BINARY);
        const uint32_t header[]{static_cast<uint32_t>(actual.Width),static_cast<uint32_t>(actual.Height)};
        if (fwrite(header,sizeof(header),1,stdout)!=1 || fflush(stdout)!=0) return 10;
        unsigned observed = 1;
        auto deadline = std::chrono::steady_clock::now();
        const auto period = std::chrono::microseconds(1000000 / fps);
        for (unsigned i=0; i<fps*seconds; ++i) {
            DWORD stillOwner=0;
            GetWindowThreadProcessId(hwnd,&stillOwner);
            if (stillOwner!=owner || !IsWindowVisible(hwnd) || GetForegroundWindow()!=active) return 9;
            auto latest = pool.TryGetNextFrame();
            if (latest) {
                if (!update(latest)) return 8;
                latest.Close();
                ++observed;
            }
            if (GetForegroundWindow()!=active || fwrite(pixels.data(),pixels.size(),1,stdout)!=1) return 10;
            // Do not rush/catch up if the encoder or capture stalls.
            deadline = (std::max)(deadline+period,std::chrono::steady_clock::now());
            std::this_thread::sleep_until(deadline);
        }
        if (fflush(stdout)!=0 || GetForegroundWindow()!=active) return 9;
        session.Close(); pool.Close();
        fprintf(stderr,"frames=%u compositor_updates=%u\n",fps*seconds,observed);
        return 0;
    } catch (...) { return 11; }
}
