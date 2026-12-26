namespace MeowLauncher.WinUI.Controls;

/// <summary>Software 2D front view of an existing Minecraft skin, not a replacement 3D renderer.</summary>
internal static class SkinFrontPixels
{
    internal const int Width = 16, Height = 32;

    /// <param name="source">Straight-alpha BGRA pixels from a validated 64×64 or 64×32 PNG.</param>
    /// <returns>Nearest-neighbor scaled, premultiplied BGRA, or null if the source is invalid/blank.</returns>
    internal static byte[]? Compose(byte[] source, int width, int height, bool slim, int scale)
    {
        if (width != 64 || height is not (32 or 64) || source.Length != width * height * 4
            || scale is < 1 or > 16) return null;
        bool legacy = height == 32;
        int arm = slim && !legacy ? 3 : 4;
        var pixels = new byte[Width * Height * 4];

        void Blit(int sx, int sy, int dx, int dy, int w, int h, bool mirror = false)
        {
            for (int y = 0; y < h; y++)
                for (int x = 0; x < w; x++)
                {
                    int si = ((sy + y) * width + sx + (mirror ? w - x - 1 : x)) * 4;
                    int di = ((dy + y) * Width + dx + x) * 4;
                    int a = source[si + 3], inv = 255 - a;
                    for (int c = 0; c < 3; c++)
                        pixels[di + c] = (byte)((source[si + c] * a + pixels[di + c] * inv + 127) / 255);
                    pixels[di + 3] = (byte)(a + (pixels[di + 3] * inv + 127) / 255);
                }
        }

        Blit(8, 8, 4, 0, 8, 8); // head
        Blit(20, 20, 4, 8, 8, 12); // torso
        Blit(44, 20, 4 - arm, 8, arm, 12); // right arm
        Blit(legacy ? 44 : 36, legacy ? 20 : 52, 12, 8, arm, 12, legacy); // left arm
        Blit(4, 20, 4, 20, 4, 12); // right leg
        Blit(legacy ? 4 : 20, legacy ? 20 : 52, 8, 20, 4, 12, legacy); // left leg
        Blit(40, 8, 4, 0, 8, 8); // hat
        if (!legacy)
        {
            Blit(20, 36, 4, 8, 8, 12); // jacket
            Blit(44, 36, 4 - arm, 8, arm, 12); // right sleeve
            Blit(52, 52, 12, 8, arm, 12); // left sleeve
            Blit(4, 36, 4, 20, 4, 12); // right trousers
            Blit(4, 52, 8, 20, 4, 12); // left trousers
        }

        if (!pixels.Where((_, index) => index % 4 == 3).Any(alpha => alpha != 0)) return null;
        if (scale == 1) return pixels;
        var scaled = new byte[Width * scale * Height * scale * 4];
        for (int y = 0; y < Height * scale; y++)
            for (int x = 0; x < Width * scale; x++)
                Buffer.BlockCopy(pixels, ((y / scale) * Width + x / scale) * 4,
                    scaled, (y * Width * scale + x) * 4, 4);
        return scaled;
    }
}
