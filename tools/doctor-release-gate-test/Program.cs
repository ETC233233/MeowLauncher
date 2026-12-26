using MeowLauncher.WinUI;
#if DOCTOR_Review
const bool expected = true;
#elif DOCTOR_Beta || DOCTOR_Release || DOCTOR_Unknown
const bool expected = false;
#else
#error Set -p:TestChannel=Review|Beta|Release|Unknown
#endif
if (BuildInfo.DoctorPreviewEnabled != expected)
    throw new InvalidOperationException("Incorrect Meow Doctor exposure for " + BuildInfo.Channel);
Console.WriteLine($"PASS channel {BuildInfo.Channel}: DoctorPreviewEnabled={BuildInfo.DoctorPreviewEnabled}");
