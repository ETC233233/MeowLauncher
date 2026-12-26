using MeowLauncher.WinUI.Controls;

int passed = 0;
void Check(bool ok, string name)
{
    if (!ok) throw new InvalidOperationException(name);
    Console.WriteLine("PASS " + name);
    passed++;
}

var classic = new byte[64 * 64 * 4];
void Fill(byte[] src, int x, int y, int w, int h, byte b, byte g, byte r, byte a = 255)
{
    for (int dy = 0; dy < h; dy++)
        for (int dx = 0; dx < w; dx++)
        {
            int i = ((y + dy) * 64 + x + dx) * 4;
            src[i] = b; src[i + 1] = g; src[i + 2] = r; src[i + 3] = a;
        }
}
bool Pixel(byte[] output, int x, int y, params byte[] expected) =>
    output.AsSpan((y * 16 + x) * 4, 4).SequenceEqual(expected);

Fill(classic, 8, 8, 8, 8, 0, 0, 255); // head
Fill(classic, 40, 8, 1, 1, 255, 0, 0, 128); // partial hat layer
Fill(classic, 20, 20, 8, 12, 9, 30, 150);
Fill(classic, 44, 20, 4, 12, 20, 30, 40); // right arm
Fill(classic, 36, 52, 4, 12, 70, 80, 90); // left arm
Fill(classic, 4, 20, 4, 12, 100, 110, 120); // right leg
Fill(classic, 20, 52, 4, 12, 130, 140, 150); // left leg
Fill(classic, 20, 36, 1, 1, 30, 40, 50); // jacket
var image = SkinFrontPixels.Compose(classic, 64, 64, false, 1)!;
Check(image.Length == 16 * 32 * 4 && Pixel(image, 4, 0, 128, 0, 127, 255), "modern head and alpha-composited hat");
Check(Pixel(image, 4, 8, 30, 40, 50, 255) && Pixel(image, 5, 8, 9, 30, 150, 255), "jacket over torso");
Check(Pixel(image, 0, 8, 20, 30, 40, 255) && Pixel(image, 15, 8, 70, 80, 90, 255), "separate right and left arms");
Check(Pixel(image, 4, 20, 100, 110, 120, 255) && Pixel(image, 11, 20, 130, 140, 150, 255), "separate right and left legs");
var slim = SkinFrontPixels.Compose(classic, 64, 64, true, 1)!;
Check(Pixel(slim, 0, 8, 0, 0, 0, 0) && Pixel(slim, 15, 8, 0, 0, 0, 0)
    && Pixel(slim, 1, 8, 20, 30, 40, 255) && Pixel(slim, 14, 8, 70, 80, 90, 255), "slim arms have 3 pixels");
var legacy = classic[..(64 * 32 * 4)];
Fill(legacy, 44, 20, 1, 1, 1, 2, 3);
Fill(legacy, 47, 20, 1, 1, 5, 6, 7);
var legacyView = SkinFrontPixels.Compose(legacy, 64, 32, false, 1)!;
Check(Pixel(legacyView, 0, 8, 1, 2, 3, 255) && Pixel(legacyView, 12, 8, 5, 6, 7, 255)
    && Pixel(legacyView, 15, 8, 1, 2, 3, 255), "legacy limbs mirrored rather than guessed");
var resized = SkinFrontPixels.Compose(classic, 64, 64, false, 10)!;
Check(resized.Length == 160 * 320 * 4
    && resized.AsSpan((0 * 160 + 40) * 4, 4).SequenceEqual(resized.AsSpan((9 * 160 + 49) * 4, 4)), "integer nearest-neighbor scaling");
Check(SkinFrontPixels.Compose(new byte[64 * 64 * 4], 64, 64, false, 1) is null
    && SkinFrontPixels.Compose(classic, 32, 64, false, 1) is null
    && SkinFrontPixels.Compose(classic, 64, 32, false, 1) is null, "blank or malformed sources rejected");
Console.WriteLine($"ALL PASS ({passed})");
