using System.Numerics;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using Microsoft.UI.Composition;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Hosting;

namespace MeowLauncher.WinUI.Controls;

public static partial class Motion
{
    private sealed record VisibilityAnimations(CompositionAnimationGroup Show, CompositionAnimationGroup Hide);
    private static readonly ConditionalWeakTable<FrameworkElement, VisibilityAnimations> VisibilityMotion = new();

    public static void AttachVisibility(FrameworkElement element, bool active = true)
    {
        // ShowSection also detaches collapsed/unvisited panels on initial load.
        // Do not access/reset an underlying visual that was never configured.
        if (!Enabled || !active)
        {
            DetachVisibility(element);
            return;
        }
        if (element.XamlRoot is null || VisibilityMotion.TryGetValue(element, out _)) return;

        try
        {
            ElementCompositionPreview.SetIsTranslationEnabled(element, true);
            var compositor = ElementCompositionPreview.GetElementVisual(element).Compositor;
            var show = compositor.CreateScalarKeyFrameAnimation();
            show.Target = "Opacity";
            show.InsertKeyFrame(0, 0); show.InsertKeyFrame(1, 1);
            show.Duration = TimeSpan.FromMilliseconds(83);
            var move = compositor.CreateVector3KeyFrameAnimation();
            move.Target = "Translation";
            move.InsertKeyFrame(0, new Vector3(0, 8, 0));
            move.InsertKeyFrame(1, Vector3.Zero,
                compositor.CreateCubicBezierEasingFunction(Vector2.Zero, new Vector2(0, 1)));
            move.Duration = TimeSpan.FromMilliseconds(167);
            var showGroup = compositor.CreateAnimationGroup(); showGroup.Add(show); showGroup.Add(move);
            var hide = compositor.CreateScalarKeyFrameAnimation();
            hide.Target = "Opacity";
            hide.InsertKeyFrame(0, 1); hide.InsertKeyFrame(1, 0);
            hide.Duration = TimeSpan.FromMilliseconds(83);
            var hideGroup = compositor.CreateAnimationGroup(); hideGroup.Add(hide);

            // Register before installing the groups so a partial registration
            // can be cleaned up if the platform rejects the second call.
            VisibilityMotion.Add(element, new VisibilityAnimations(showGroup, hideGroup));
            ElementCompositionPreview.SetImplicitShowAnimation(element, showGroup);
            ElementCompositionPreview.SetImplicitHideAnimation(element, hideGroup);
        }
        catch (Exception ex) when (ex is ArgumentException or COMException)
        {
            App.Trace($"Motion visibility attach unavailable: {ex.GetType().Name} 0x{ex.HResult:X8}");
            DetachVisibility(element);
        }
    }

    private static void DetachVisibility(FrameworkElement element)
    {
        if (!VisibilityMotion.TryGetValue(element, out var animations)) return;
        VisibilityMotion.Remove(element);

        // These are XAML-owned implicit groups. Stop them through the element,
        // not by calling Visual.StopAnimation("Translation") on a property set
        // that may not exist (or may have been torn down for a collapsed panel).
        // Optional animation failure must never prevent a settings section switch.
        Cleanup(() => ElementCompositionPreview.SetImplicitShowAnimation(element, null));
        Cleanup(() => ElementCompositionPreview.SetImplicitHideAnimation(element, null));
        Cleanup(() => element.StopAnimation(animations.Show));
        Cleanup(() => element.StopAnimation(animations.Hide));
        Cleanup(() => element.Opacity = 1);
        Cleanup(() => element.Translation = Vector3.Zero);
    }

    private static void Cleanup(Action action)
    {
        try { action(); }
        catch (Exception ex) when (ex is ArgumentException or COMException)
        {
            App.Trace($"Motion visibility cleanup unavailable: {ex.GetType().Name} 0x{ex.HResult:X8}");
        }
    }
}
