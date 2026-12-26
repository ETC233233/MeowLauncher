using MeowLauncher.WinUI.Models;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Automation;
using Windows.Storage.Pickers;

namespace MeowLauncher.WinUI.Services;

/// <summary>实例 Java 选择、运行时管理及缺失版本的下载引导。</summary>
public static class JavaGuide
{
    internal const string ManageRuntimeTag = "java-management";

    internal static void SetRuntimeChoices(ComboBox choices, IReadOnlyList<JavaInfo> runtimes, string? currentPath = null)
    {
        choices.Items.Clear();
        if (currentPath is not null)
            choices.Items.Add(new ComboBoxItem { Content = "按实例版本自动选择", Tag = "" });

        foreach (var runtime in runtimes)
        {
            var item = new ComboBoxItem { Content = runtime.Label, Tag = runtime.Path };
            ToolTipService.SetToolTip(item, runtime.Path);
            choices.Items.Add(item);
        }
        if (currentPath is null) return;

        var selected = choices.Items.OfType<ComboBoxItem>()
            .FirstOrDefault(item => string.Equals(item.Tag as string, currentPath, StringComparison.OrdinalIgnoreCase));
        if (selected is null)
        {
            selected = new ComboBoxItem { Content = "此实例已指定的 Java", Tag = currentPath };
            ToolTipService.SetToolTip(selected, currentPath);
            choices.Items.Add(selected);
        }
        choices.Items.Add(new ComboBoxItem { Content = "Java 管理…", Tag = ManageRuntimeTag });
        choices.SelectedItem = selected;
    }

    public static async Task<string?> ChooseRuntimeAsync(string message)
    {
        var root = App.MainWindow?.Content?.XamlRoot;
        if (root is null) return null;

        while (true)
        {
            var scan = await App.Backend.GetJavaScanAsync();
            var choices = new ComboBox
            {
                IsEditable = false,
                PlaceholderText = "选择已添加或检测到的 Java",
                HorizontalAlignment = HorizontalAlignment.Stretch,
                IsEnabled = scan.Ok && scan.Items.Count > 0,
            };
            SetRuntimeChoices(choices, scan.Items);
            var currentHint = scan.Ok && scan.Items.Count == 0 ? "没有可选的 Java，请先打开 Java 管理。"
                : scan.Ok ? "" : scan.Message;
            var hint = new TextBlock { Text = currentHint, TextWrapping = TextWrapping.Wrap };
            var body = new StackPanel { Spacing = 8, MinWidth = 360 };
            body.Children.Add(new TextBlock { Text = message, TextWrapping = TextWrapping.Wrap });
            body.Children.Add(choices);
            body.Children.Add(hint);
            var dialog = new ContentDialog
            {
                Title = "选择本次启动的 Java",
                Content = body,
                PrimaryButtonText = "仅本次使用",
                SecondaryButtonText = "Java 管理",
                CloseButtonText = "取消",
                IsPrimaryButtonEnabled = false,
                XamlRoot = root,
            };
            choices.SelectionChanged += (_, _) => dialog.IsPrimaryButtonEnabled = choices.SelectedItem is ComboBoxItem;
            dialog.PrimaryButtonClick += (_, args) =>
            {
                if (choices.SelectedItem is ComboBoxItem { Tag: string path } && File.Exists(path)) return;
                args.Cancel = true;
                hint.Text = "此 Java 已不可用，请打开 Java 管理重新添加。";
            };
            var result = await dialog.ShowAsync();
            if (result == ContentDialogResult.Primary)
                return (choices.SelectedItem as ComboBoxItem)?.Tag as string;
            if (result != ContentDialogResult.Secondary) return null;
            await ManageRuntimesAsync();
        }
    }

    internal static async Task ManageRuntimesAsync()
    {
        if (App.MainWindow is not { } main || main.Content?.XamlRoot is not { } root) return;

        var add = new Button { Content = "添加 Java…" };
        var refresh = new Button { Content = "重新检测" };
        var actions = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
        actions.Children.Add(add);
        actions.Children.Add(refresh);

        var status = new TextBlock { TextWrapping = TextWrapping.Wrap };
        var entries = new StackPanel { Spacing = 10 };
        var list = new ScrollViewer
        {
            MaxHeight = 320,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
            Content = entries,
        };
        var body = new StackPanel { Spacing = 12, MinWidth = 360, MaxWidth = 480 };
        body.Children.Add(actions);
        body.Children.Add(status);
        body.Children.Add(list);

        void SetBusy(bool busy) => add.IsEnabled = refresh.IsEnabled = !busy;
        async Task RefreshAsync()
        {
            status.Text = "正在检测 Java…";
            var scan = await App.Backend.GetJavaScanAsync();
            entries.Children.Clear();
            status.Text = !scan.Ok ? scan.Message
                : scan.Items.Count == 0 ? "尚无可选的 Java。" : $"可用 Java · {scan.Items.Count} 个";
            foreach (var runtime in scan.Items)
            {
                var row = new StackPanel { Spacing = 4 };
                row.Children.Add(new TextBlock { Text = runtime.Label });
                row.Children.Add(new TextBlock { Text = runtime.Path, TextWrapping = TextWrapping.Wrap, Opacity = 0.72 });
                entries.Children.Add(row);
            }
        }

        add.Click += async (_, _) =>
        {
            SetBusy(true);
            try
            {
                var picker = new FileOpenPicker();
                picker.FileTypeFilter.Add(".exe");
                WinRT.Interop.InitializeWithWindow.Initialize(picker, main.WindowHandle);
                var file = await picker.PickSingleFileAsync();
                if (file is null) return;
                var executable = file.Name.ToLowerInvariant();
                if (executable is not ("java.exe" or "javaw.exe") || !File.Exists(file.Path))
                {
                    status.Text = "请选择 Java 安装目录中的 java.exe 或 javaw.exe。";
                    return;
                }
                var path = file.Path;
                if (executable == "javaw.exe" && Path.GetDirectoryName(path) is { } folder)
                {
                    var console = Path.Combine(folder, "java.exe");
                    if (File.Exists(console)) path = console;
                }
                if (!RegisterRuntime(path))
                {
                    status.Text = "无法保存 Java，请重试。";
                    return;
                }
                await RefreshAsync();
            }
            catch (Exception ex) { status.Text = Diagnostics.FriendlyMessage(ex); }
            finally { SetBusy(false); }
        };
        refresh.Click += async (_, _) =>
        {
            SetBusy(true);
            try { await RefreshAsync(); }
            catch (Exception ex) { status.Text = Diagnostics.FriendlyMessage(ex); }
            finally { SetBusy(false); }
        };

        var version = new ComboBox { Header = "下载运行时的版本", ItemsSource = new[] { 8, 16, 17, 21, 25 }, SelectedItem = 17 };
        AutomationProperties.SetAutomationId(version, "JavaManageDownloadVersion");
        body.Children.Add(version);
        var dialog = new ContentDialog { Title = "Java 管理", Content = body,
            SecondaryButtonText = "下载所选 Java…", CloseButtonText = "关闭", XamlRoot = root };
        AutomationProperties.SetAutomationId(dialog, "JavaManageDialog");
        dialog.Opened += async (_, _) =>
        {
            SetBusy(true);
            try { await RefreshAsync(); }
            catch (Exception ex) { status.Text = Diagnostics.FriendlyMessage(ex); }
            finally { SetBusy(false); }
        };
        while (await dialog.ShowAsync() == ContentDialogResult.Secondary)
            if (version.SelectedItem is int major) await OfferInstallAsync(major);
    }

    private static bool RegisterRuntime(string path)
    {
        if (App.MainWindow is not { } main) return false;
        return JavaInstallContinuation.Register(path, main.Preferences.JavaRuntimePaths ??= new(),
            () => AppPreferencesStore.Save(main.Preferences),
            p => AppPreferencesStore.Load().JavaRuntimePaths?.Contains(p, StringComparer.OrdinalIgnoreCase) == true);
    }

    public static async Task<string?> OfferInstallAsync(int major)
    {
        if (App.MainWindow is not { } main || main.Content?.XamlRoot is not { } root || major <= 0) return null;
        BackendClient.JavaPlan plan;
        try { plan = await App.Backend.GetJavaInstallPlanAsync(major); }
        catch (Exception ex)
        {
            await new ContentDialog { Title = "无法选择 Java 安装位置", Content = Diagnostics.FriendlyMessage(ex),
                CloseButtonText = "关闭", XamlRoot = root }.ShowAsync();
            return null;
        }

        var system = new RadioButton { Content = "系统默认目录（需要管理员权限）", GroupName = "JavaDestination", IsChecked = true };
        var custom = new RadioButton { Content = "自定义目录（可写目录无需管理员权限）", GroupName = "JavaDestination" };
        var error = new TextBlock { TextWrapping = TextWrapping.Wrap };
        var details = new StackPanel { Spacing = 8, MinWidth = 340, MaxWidth = 460 };
        details.Children.Add(system);
        details.Children.Add(new TextBlock { Text = plan.System, TextWrapping = TextWrapping.Wrap, Opacity = 0.72 });
        details.Children.Add(custom);
        details.Children.Add(new TextBlock { Text = $"在所选文件夹下创建 {Path.GetFileName(plan.System)}，不会覆盖已有目录。",
            TextWrapping = TextWrapping.Wrap, Opacity = 0.72 });
        details.Children.Add(error);
        var ask = new ContentDialog { Title = $"安装 Java {major} · {plan.Label}", Content = details,
            PrimaryButtonText = "安装到系统目录", CloseButtonText = "取消", XamlRoot = root };
        system.Checked += (_, _) => ask.PrimaryButtonText = "安装到系统目录";
        custom.Checked += (_, _) => ask.PrimaryButtonText = "选择文件夹…";
        AutomationProperties.SetAutomationId(ask, "JavaInstallDestinationDialog");
        AutomationProperties.SetAutomationId(system, "JavaInstallSystemDestination");
        AutomationProperties.SetAutomationId(custom, "JavaInstallCustomDestination");
        AutomationProperties.SetAutomationId(error, "JavaInstallResultMessage");
        while (await ask.ShowAsync() == ContentDialogResult.Primary)
        {
            var isCustom = custom.IsChecked == true;
            var directory = "";
            if (isCustom)
            {
                try
                {
                    var picker = new FolderPicker();
                    picker.FileTypeFilter.Add("*");
                    WinRT.Interop.InitializeWithWindow.Initialize(picker, main.WindowHandle);
                    var folder = await picker.PickSingleFolderAsync();
                    if (folder is null) continue;
                    directory = folder.Path;
                }
                catch (Exception ex) { error.Text = Diagnostics.FriendlyMessage(ex); continue; }
            }
            var label = new TextBlock { Text = "正在准备安装…", TextWrapping = TextWrapping.Wrap };
            var body = new StackPanel { Spacing = 12, MinWidth = 340, MaxWidth = 460 };
            body.Children.Add(new TextBlock { Text = isCustom ? Path.Combine(directory, Path.GetFileName(plan.System)) : plan.System,
                TextWrapping = TextWrapping.Wrap });
            body.Children.Add(label);
            body.Children.Add(new ProgressBar { IsIndeterminate = true });
            var busy = new ContentDialog { Title = $"正在安装 Java {major}", Content = body, XamlRoot = root };
            AutomationProperties.SetAutomationId(busy, "JavaInstallProgressDialog");
            var shown = busy.ShowAsync();
            try
            {
                var result = await App.Backend.InstallJavaAsync(major, plan, isCustom ? "custom" : "system", directory,
                    new Progress<string>(stage => label.Text = stage));
                if (result.Ok && result.Path is { Length: > 0 } path)
                {
                    if (RegisterRuntime(path)) return path;
                    error.Text = $"Java 已安装在 {path}，但未能保存到运行时列表。请重试或在 Java 管理中手动添加。";
                }
                else error.Text = result.Message;
            }
            catch (Exception ex) { error.Text = Diagnostics.FriendlyMessage(ex); }
            finally
            {
                busy.Hide();
                await shown;
            }
        }
        return null;
    }
}
