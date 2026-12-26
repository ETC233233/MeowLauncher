// Link the production visibility registration method. Substitute native objects
// to run the lifecycle on non-Windows CI; this is not a native compositor test.
using System.Numerics;
using Microsoft.UI.Composition;

namespace MeowLauncher.WinUI
{
    internal static class App { internal static void Trace(string message) { } }
}
namespace MeowLauncher.WinUI.Controls
{
    public static partial class Motion { public static bool Enabled { get; set; } = true; }
}
namespace Microsoft.UI.Xaml
{
    public class FrameworkElement
    {
        public object? XamlRoot { get; set; }
        public double Opacity { get; set; } = 1;
        public Vector3 Translation { get; set; }
        public bool FailStop { get; set; }
        public CompositionAnimationGroup? Show, Hide;
        public int AttachCalls, DetachCalls, StopCalls;
        public void StopAnimation(CompositionAnimationGroup animation)
        {
            StopCalls++;
            if (FailStop) throw new ArgumentException("Detached compositor property");
        }
    }
}
namespace Microsoft.UI.Xaml.Hosting
{
    public static class ElementCompositionPreview
    {
        public static bool FailHideAttach { get; set; }
        public static void SetIsTranslationEnabled(FrameworkElement element, bool enabled)
        {
            if (element.XamlRoot is null) throw new ArgumentException("Not joined to XAML");
        }
        public static Visual GetElementVisual(FrameworkElement element)
        {
            if (element.XamlRoot is null) throw new ArgumentException("Not joined to XAML");
            return new();
        }
        public static void SetImplicitShowAnimation(FrameworkElement element, CompositionAnimationGroup? group)
        {
            if (group is null) element.DetachCalls++; else element.AttachCalls++;
            element.Show = group;
        }
        public static void SetImplicitHideAnimation(FrameworkElement element, CompositionAnimationGroup? group)
        {
            if (group is not null && FailHideAttach) throw new ArgumentException("Invalid animation target");
            if (group is null) element.DetachCalls++; else element.AttachCalls++;
            element.Hide = group;
        }
    }
}
namespace Microsoft.UI.Composition
{
    public class Visual { public Compositor Compositor => new(); }
    public class Compositor
    {
        public ScalarKeyFrameAnimation CreateScalarKeyFrameAnimation() => new();
        public Vector3KeyFrameAnimation CreateVector3KeyFrameAnimation() => new();
        public CompositionAnimationGroup CreateAnimationGroup() => new();
        public object CreateCubicBezierEasingFunction(Vector2 a, Vector2 b) => new();
    }
    public class CompositionAnimation { public string Target { get; set; } = ""; public TimeSpan Duration { get; set; } }
    public class ScalarKeyFrameAnimation : CompositionAnimation { public void InsertKeyFrame(float progress, float value) { } }
    public class Vector3KeyFrameAnimation : CompositionAnimation
    {
        public void InsertKeyFrame(float progress, Vector3 value, object? easing = null) { }
    }
    public class CompositionAnimationGroup
    {
        public List<CompositionAnimation> Animations { get; } = [];
        public void Add(CompositionAnimation animation) => Animations.Add(animation);
    }
}
