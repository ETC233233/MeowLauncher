using System.Collections.ObjectModel;
using System.Diagnostics;
using MeowLauncher.WinUI.Models;
using MeowLauncher.WinUI.Services;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Navigation;
using Windows.ApplicationModel.DataTransfer;
using Windows.Storage;
using Windows.UI;

namespace MeowLauncher.WinUI.Views;

public sealed partial class ModsPage : Page, IPageSearchFilter
{
    private readonly ObservableCollection<ModInfo> _items = new();
    private List<ModInfo> _all = new();
    private string _versionId = "";
    private string _versionRoot = "";
    private string _query = "";
    private string _dir = "";
    private bool _vanilla;
    private bool _loading;
    private bool _busy;
    private bool _ready;
    private sealed record ModTarget(string Version, string Root, string Run);
    private ModTarget? CurrentTarget => _ready && !_loading && _versionId.Length > 0
        && Path.IsPathFullyQualified(_dir) && Path.IsPathFullyQualified(_versionRoot) && Path.GetDirectoryName(_dir) is { } run
        ? new(_versionId, _versionRoot, run) : null;
    private string _filter = "all";
    private bool _suppressFilter;

    public ModsPage()
    {
        InitializeComponent();
        ModList.ItemsSource = _items;

        // 默认选中「全部」：走控件自身的选中态，不再由代码刷 Background。
        _suppressFilter = true;
        FilterAll.IsChecked = true;
        _suppressFilter = false;
    }

    protected override async void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        if (e.Parameter is TabNav)
        {
            PageHeader.Visibility = Visibility.Collapsed;
            PageRoot.Padding = new Thickness(0, 0, 0, 24);
            PageRoot.RowSpacing = 6;
            PageRoot.RowDefinitions[0].Height = new GridLength(0);
        }
        await LoadAsync();
    }

    private async Task LoadAsync()
    {
        if (_loading) return;
        _loading = true;
        _ready = false;
        UpdateControls();
        var previous = (_versionId, _versionRoot);
        _versionId = _versionRoot = "";
        _all.Clear();
        _items.Clear();
        _dir = "";
        ModCountText.Text = "";
        LoadingPanel.Visibility = Visibility.Visible;
        EmptyHost.Visibility = Visibility.Collapsed;
        RetryButton.Visibility = SelectInstanceButton.Visibility = Visibility.Collapsed;
        ModList.Visibility = Visibility.Collapsed;
        RefreshButton.IsEnabled = false;
        try
        {
            var snapshot = App.MainWindow?.Snapshot ?? await App.Backend.GetSnapshotAsync();
            if (snapshot is not { Ok: true })
            {
                ShowError("后台无响应，请重新读取。");
                return;
            }
            if (snapshot.Current is not { } current || string.IsNullOrWhiteSpace(current.Id))
            {
                _updates.Clear();
                ShowNoInstance();
                return;
            }
            _versionId = current.Id;
            _versionRoot = string.IsNullOrWhiteSpace(current.Root) ? snapshot.GameDir : current.Root;
            if (previous != (_versionId, _versionRoot)) _updates.Clear();
            if (!Path.IsPathFullyQualified(_versionRoot))
            {
                ShowError("找不到实例的游戏目录，请重新选择实例。");
                return;
            }

            _vanilla = string.IsNullOrWhiteSpace(current.Loader)
                || current.Loader.Equals("vanilla", StringComparison.OrdinalIgnoreCase);
            var result = await App.Backend.GetModsAsync(_versionId, _versionRoot);
            if (result is not { Ok: true } || !Path.IsPathFullyQualified(result.Dir))
            {
                ShowError(result is { Ok: false } ? result.Message : "无法读取实例的 Mod 目录。");
                return;
            }
            if (!string.Equals(result.Version, _versionId, StringComparison.OrdinalIgnoreCase))
            {
                ShowError("实例已改变，请重新读取。");
                return;
            }

            _versionId = result.Version;
            _dir = result.Dir;
            _all = result.Mods ?? new List<ModInfo>();
            // 检查更新的结果跟着文件名带过来；文件已被换掉/删掉的自然对不上，就不再显示。
            foreach (var mod in _all)
                if (_updates.TryGetValue(mod.File, out var pending)) mod.Update = pending;
            _ready = true;
            ApplyFilter();
        }
        catch (Exception ex)
        {
            ShowError($"读取 Mod 列表失败：{Diagnostics.FriendlyMessage(ex)}");
        }
        finally
        {
            _loading = false;
            LoadingPanel.Visibility = Visibility.Collapsed;
            RefreshButton.IsEnabled = true;
            UpdateControls();
        }
    }

    private void UpdateControls()
    {
        var available = _ready && !_loading;
        var hasMods = available && _all.Count > 0;
        ImportButton.IsEnabled = available && !_busy;
        OpenFolderButton.IsEnabled = available;
        CheckUpdatesButton.IsEnabled = hasMods && !_busy;
        QueryBox.IsEnabled = hasMods;
        FilterAll.IsEnabled = FilterEnabled.IsEnabled = FilterDisabled.IsEnabled = hasMods;
        if (!hasMods)
        {
            QueryBox.IsFilter = false;
            FilterEnabled.Visibility = FilterDisabled.Visibility = Visibility.Collapsed;
        }
    }

    private void ShowNoInstance()
    {
        _ready = false;
        EmptyPanel.Glyph = "\uE8B7";
        EmptyPanel.Title = "尚未选择实例";
        EmptyPanel.Hint = "请先选择一个已安装的实例，或前往「获取」安装游戏。";
        RetryButton.Visibility = Visibility.Collapsed;
        SelectInstanceButton.Visibility = Visibility.Visible;
        EmptyHost.Visibility = Visibility.Visible;
        ModList.Visibility = Visibility.Collapsed;
    }

    private void SelectInstance_Click(object sender, RoutedEventArgs e)
        => App.MainWindow?.Navigate("versions");

    private void ShowError(string message)
    {
        _ready = false;
        SelectInstanceButton.Visibility = Visibility.Collapsed;
        EmptyPanel.Glyph = "\uE783";
        EmptyPanel.Title = "读取 Mod 列表失败";
        EmptyPanel.Hint = ClipText(message);
        RetryButton.Visibility = Visibility.Visible;
        EmptyHost.Visibility = Visibility.Visible;
        ModList.Visibility = Visibility.Collapsed;
    }

    private void QueryBox_QueryChanged(object? sender, string text)
    {
        _query = (text ?? string.Empty).Trim();
        ApplyFilter();
    }

    public bool TryFocusSearch() => QueryBox.IsEnabled && QueryBox.FocusInput();

    public void ApplySearch(string query)
    {
        QueryBox.Text = query ?? string.Empty;
        _query = (query ?? string.Empty).Trim();
        ApplyFilter();
    }

    private void ApplyFilter()
    {
        if (!_ready) return;
        var enabled = _all.Count(m => m.Enabled);
        var disabled = _all.Count - enabled;
        FilterEnabled.Visibility = enabled > 0 ? Visibility.Visible : Visibility.Collapsed;
        FilterDisabled.Visibility = disabled > 0 ? Visibility.Visible : Visibility.Collapsed;
        // 一个 Mod 都没有时没有可筛的东西，搜索框退回放大镜，不留漏斗按钮。
        QueryBox.IsFilter = _all.Count > 0;

        // 当前筛选如果已经没有任何结果，退回「全部」，避免停在一个空的分段上。
        if ((_filter == "enabled" && enabled == 0) || (_filter == "disabled" && disabled == 0))
        {
            _filter = "all";
            _suppressFilter = true;
            FilterAll.IsChecked = true;
            _suppressFilter = false;
        }
        var updatable = _all.Count(m => m.Update is not null);
        ModCountText.Text = updatable > 0 ? $"{_all.Count} 个 Mod · {updatable} 个可更新" : $"{_all.Count} 个 Mod";

        // 页内搜索框（QueryBox）按名称过滤，再叠加启用状态筛选。
        IEnumerable<ModInfo> filtered = _all;
        if (_query.Length > 0)
        {
            filtered = filtered.Where(m =>
                m.DisplayName.Contains(_query, StringComparison.OrdinalIgnoreCase) ||
                m.EnglishName.Contains(_query, StringComparison.OrdinalIgnoreCase) ||
                m.ModId.Contains(_query, StringComparison.OrdinalIgnoreCase) ||
                m.File.Contains(_query, StringComparison.OrdinalIgnoreCase));
        }
        if (_filter == "enabled") filtered = filtered.Where(m => m.Enabled);
        else if (_filter == "disabled") filtered = filtered.Where(m => !m.Enabled);

        var list = filtered.ToList();
        _items.Clear();
        foreach (var mod in list) _items.Add(mod);
        EmptyPanel.Glyph = "\uE8B7";
        RetryButton.Visibility = SelectInstanceButton.Visibility = Visibility.Collapsed;

        if (list.Count > 0)
        {
            ModList.Visibility = Visibility.Visible;
            EmptyHost.Visibility = Visibility.Collapsed;
            return;
        }

        ModList.Visibility = Visibility.Collapsed;
        EmptyHost.Visibility = Visibility.Visible;
        if (_all.Count == 0)
        {
            EmptyPanel.Title = _vanilla ? "原版实例不支持加载模组" : "这个实例还没有 Mod";
            EmptyPanel.Hint = _vanilla ? "可前往修改版本页加装mod加载器。" : "可前往在线资源页下载，或将已有mod的拖入此窗口或文件夹。";
        }
        else if (_query.Length != 0)
        {
            EmptyPanel.Glyph = "\uE721";
            EmptyPanel.Title = "没有匹配的 Mod";
            EmptyPanel.Hint = "试试更短的关键词，或清空搜索。";
        }
        else
        {
            EmptyPanel.Title = _filter == "enabled" ? "没有已启用的 Mod" : "没有已停用的 Mod";
            EmptyPanel.Hint = "把筛选切回「全部」看看完整的 Mod 列表。";
        }
    }

    private void Filter_Checked(object sender, RoutedEventArgs e)
    {
        if (_suppressFilter) return;
        if (sender is not RadioButton { Tag: string filter }) return;
        if (string.Equals(_filter, filter, StringComparison.Ordinal)) return;
        _filter = filter;
        ApplyFilter();
    }

    /// <summary>组内 ←/→ 切换单选：RadioButton 默认只移焦点，这里补上「选中跟着焦点走」。</summary>
    private void ChipGroup_KeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key is not (Windows.System.VirtualKey.Left or Windows.System.VirtualKey.Right)) return;
        if (sender is not Panel panel) return;
        var chips = panel.Children.OfType<RadioButton>().Where(c => c.Visibility == Visibility.Visible).ToList();
        if (chips.Count == 0) return;
        var index = chips.FindIndex(c => c.IsChecked == true);
        if (index < 0) index = 0;
        var next = e.Key == Windows.System.VirtualKey.Left ? index - 1 : index + 1;
        if (next < 0 || next >= chips.Count) return;
        chips[next].IsChecked = true;
        chips[next].Focus(FocusState.Keyboard);
        e.Handled = true;
    }

    private readonly Dictionary<string, ModUpdate> _updates = new(StringComparer.OrdinalIgnoreCase);

    private async void CheckUpdates_Click(object sender, RoutedEventArgs e)
    {
        if (_busy || CurrentTarget is null || _all.Count == 0) return;
        _busy = true;
        UpdateControls();
        CheckUpdatesText.Text = "正在检查…";
        try
        {
            var result = await App.Backend.CheckModUpdatesAsync(_versionId, _versionRoot);
            if (!result.Ok)
            {
                ShowToast($"检查更新失败：{ClipText(result.Message)}", InfoBarSeverity.Error);
                return;
            }
            _updates.Clear();
            foreach (var u in result.Updates) _updates[u.File] = u;
            foreach (var mod in _all)
                mod.Update = _updates.TryGetValue(mod.File, out var found) ? found : null;
            ApplyFilter();
            ShowToast(result.Updates.Count == 0
                    ? $"已检查 {result.Checked} 个 Mod，都是最新版（只能识别 Modrinth / CurseForge 上有的文件）。"
                    : $"已检查 {result.Checked} 个 Mod，{result.Updates.Count} 个有新版本。",
                InfoBarSeverity.Success);
        }
        finally
        {
            _busy = false;
            UpdateControls();
            CheckUpdatesText.Text = "检查更新";
        }
    }

    private async void UpdateMod_Click(object sender, RoutedEventArgs e)
    {
        if (_busy) return;
        if (sender is not Button { Tag: string file } button || string.IsNullOrWhiteSpace(file)) return;
        if (!_updates.TryGetValue(file, out var update)) return;

        _busy = true;
        UpdateControls();
        button.IsEnabled = false;
        button.Content = "更新中…";
        try
        {
            var result = await App.Backend.UpdateModAsync(_versionId, update, _versionRoot);
            if (result.Ok) _updates.Remove(file);
            ShowToast(result.Message, result.Ok ? InfoBarSeverity.Success : InfoBarSeverity.Error);
            await LoadAsync();
        }
        finally
        {
            _busy = false;
            UpdateControls();
        }
    }

    /// <summary>点一行 = 去「获取 › 在线资源」搜这个 Mod（行内的启用 / 更新 / 删除按钮自己处理点击，不会走到这里）。</summary>
    private async void ModList_ItemClick(object sender, ItemClickEventArgs e)
    {
        if (e.ClickedItem is not ModInfo mod) return;
        // 先按文件哈希认项目：认得出就直接开详情子页；认不出（自编译、非 Modrinth）再退回按名字搜。
        if (!string.IsNullOrWhiteSpace(mod.File) && !mod.CanMove && !string.IsNullOrWhiteSpace(_versionId))
        {
            try
            {
                var hit = await App.Backend.GetModProjectAsync(_versionId, mod.File, _versionRoot);
                if (hit.Ok && hit.ProjectId.Length > 0)
                {
                    var info = await App.Backend.GetProjectInfoAsync(hit.ProjectId);
                    var project = new ModrinthProject
                    {
                        Description = info.Description,
                        Downloads = info.Downloads,
                        Follows = info.Followers,
                        GameVersions = info.GameVersions,
                        Loaders = info.Loaders,
                        Id = hit.ProjectId,
                        Slug = hit.Slug,
                        Title = string.IsNullOrWhiteSpace(hit.Title) ? mod.DisplayName : hit.Title,
                        IconUrl = hit.IconUrl,
                        PageUrl = $"https://modrinth.com/mod/{(hit.Slug.Length > 0 ? hit.Slug : hit.ProjectId)}",
                        ProjectType = info.Ok ? info.ProjectType : "mod",
                    };
                    App.MainWindow?.OpenOnlineProject(project, _versionId, _versionRoot);
                    return;
                }
            }
            catch { /* 查不到就按名字搜 */ }
        }
        var query = !string.IsNullOrWhiteSpace(mod.Name) ? mod.Name
            : !string.IsNullOrWhiteSpace(mod.ModId) ? mod.ModId
            : System.IO.Path.GetFileNameWithoutExtension(mod.File ?? "");
        if (string.IsNullOrWhiteSpace(query)) return;
        App.MainWindow?.OpenOnline(query.Trim());
    }

    private async void MoveMisplaced_Click(object sender, RoutedEventArgs e)
    {
        if (_busy) return;
        if (sender is not Button { Tag: string file } button || string.IsNullOrWhiteSpace(file)) return;
        var mod = _all.FirstOrDefault(m => m.File == file);
        if (mod is null || !mod.CanMove) return;

        _busy = true;
        UpdateControls();
        button.IsEnabled = false;
        try
        {
            var result = await App.Backend.MoveMisplacedAsync(file, _versionId, mod.Misplaced, _versionRoot);
            ShowToast(result.Message, result.Ok ? InfoBarSeverity.Success : InfoBarSeverity.Error);
            await LoadAsync();
        }
        finally
        {
            _busy = false;
            UpdateControls();
            button.IsEnabled = true;
        }
    }
    private async void Toggle_Click(object sender, RoutedEventArgs e)
    {
        if (_busy || CurrentTarget is not { } target) return;
        if (sender is not Button { Tag: string file } button || string.IsNullOrWhiteSpace(file)) return;

        _busy = true;
        UpdateControls();
        button.IsEnabled = false;
        try
        {
            var result = await App.Backend.ToggleModAsync(file, target.Version, target.Root, target.Run);
            ShowToast(result.Message, result.Ok ? InfoBarSeverity.Success : InfoBarSeverity.Error);
            await LoadAsync();
        }
        finally
        {
            _busy = false;
            UpdateControls();
            button.IsEnabled = true;
        }
    }

    private async void Delete_Click(object sender, RoutedEventArgs e)
    {
        if (_busy || CurrentTarget is not { } target) return;
        if (sender is not Button { Tag: string file } button || string.IsNullOrWhiteSpace(file)) return;

        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot,
            Title = "移除 Mod",
            Content = $"将「{target.Version}」中的 {file} 移到回收目录？",
            PrimaryButtonText = "移到回收目录",
            CloseButtonText = "取消",
            DefaultButton = ContentDialogButton.Close,
        };

        if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
        _busy = true;
        UpdateControls();
        button.IsEnabled = false;
        try
        {
            var result = await App.Backend.DeleteModAsync(file, target.Version, target.Root, target.Run);
            ShowToast(result.Message, result.Ok ? InfoBarSeverity.Success : InfoBarSeverity.Error);
            await LoadAsync();
        }
        finally
        {
            _busy = false;
            UpdateControls();
            button.IsEnabled = true;
        }
    }

    private async void Import_Click(object sender, RoutedEventArgs e)
    {
        if (_busy || CurrentTarget is not { } target) return;
        try
        {
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            WinRT.Interop.InitializeWithWindow.Initialize(picker, App.MainWindow.WindowHandle);
            picker.SuggestedStartLocation = Windows.Storage.Pickers.PickerLocationId.Downloads;
            foreach (var ext in new[] { ".jar", ".zip" }) picker.FileTypeFilter.Add(ext);
            var files = await picker.PickMultipleFilesAsync();
            if (files.Count > 0) await ImportModsAsync(files, target);
        }
        catch (Exception ex) { ShowToast($"无法选择文件：{ex.Message}", InfoBarSeverity.Error); }
    }

    private void Mods_DragOver(object sender, DragEventArgs e)
    {
        if (_busy || CurrentTarget is null || !e.DataView.Contains(StandardDataFormats.StorageItems)) return;
        e.AcceptedOperation = DataPackageOperation.Copy;
        e.DragUIOverride.Caption = $"导入 Mod 到 {_versionId}";
        e.Handled = true;
    }

    private async void Mods_Drop(object sender, DragEventArgs e)
    {
        if (_busy || CurrentTarget is not { } target || !e.DataView.Contains(StandardDataFormats.StorageItems)) return;
        e.Handled = true;
        var deferral = e.GetDeferral();
        List<StorageFile> files;
        try
        {
            files = (await e.DataView.GetStorageItemsAsync()).OfType<StorageFile>()
                .Where(file => file.FileType.Equals(".jar", StringComparison.OrdinalIgnoreCase)
                            || file.FileType.Equals(".zip", StringComparison.OrdinalIgnoreCase))
                .ToList();
        }
        catch (Exception ex)
        {
            ShowToast($"无法读取拖入的文件：{ex.Message}", InfoBarSeverity.Error);
            return;
        }
        finally { deferral.Complete(); }
        if (files.Count == 0)
        {
            ShowToast("请拖入 .jar 或 .zip Mod 文件。整合包请拖到「获取」页。", InfoBarSeverity.Warning);
            return;
        }
        await ImportModsAsync(files, target);
    }

    private async Task ImportModsAsync(IReadOnlyList<StorageFile> files, ModTarget target)
    {
        if (_busy) { ShowToast("正在操作其他 Mod，请稍后再导入。", InfoBarSeverity.Warning); return; }
        _busy = true;
        UpdateControls();
        try
        {
            var imported = 0;
            var lastError = "";
            foreach (var file in files)
            {
                var result = await App.Backend.ImportAssetAsync("mod", target.Version, file.Path, target.Root, target.Run);
                if (result.Ok) imported++;
                else lastError = result.Message;
            }

            if (imported == 0)
            {
                ShowToast(string.IsNullOrWhiteSpace(lastError) ? "没有可导入的 Mod。" : lastError, InfoBarSeverity.Error);
                return;
            }
            ShowToast(imported == files.Count ? $"已导入 {imported} 个 Mod 到 {target.Version}。"
                : $"已导入 {imported} / {files.Count} 个 Mod。{lastError}",
                imported == files.Count ? InfoBarSeverity.Success : InfoBarSeverity.Warning);
            await LoadAsync();
        }
        catch (Exception ex) { ShowToast($"导入 Mod 失败：{ex.Message}", InfoBarSeverity.Error); }
        finally { _busy = false; UpdateControls(); }
    }

    private async void Refresh_Click(object sender, RoutedEventArgs e) => await LoadAsync();

    private async void Retry_Click(object sender, RoutedEventArgs e)
    {
        RetryButton.IsEnabled = false;
        try
        {
            await LoadAsync();
        }
        finally
        {
            RetryButton.IsEnabled = true;
        }
    }

    private void OpenFolder_Click(object sender, RoutedEventArgs e)
    {
        if (CurrentTarget is null) return;
        try
        {
            Process.Start(new ProcessStartInfo
            {
                FileName = "explorer.exe",
                Arguments = $"\"{_dir}\"",
                UseShellExecute = true,
            });
        }
        catch (Exception ex)
        {
            ShowToast($"打开目录失败：{Diagnostics.FriendlyMessage(ex)}", InfoBarSeverity.Error);
        }
    }

    private void Home_Tapped(object sender, Microsoft.UI.Xaml.Input.TappedRoutedEventArgs e) =>
        App.MainWindow.Navigate("home");

    private static void ShowToast(string message, InfoBarSeverity severity) =>
        TaskCenter.PostFeedback(severity, "Mod 管理", message);

    private static string ClipText(string? message)
    {
        var text = (message ?? "").Trim();
        return text.Length <= 160 ? text : text[..160] + "…";
    }
}

/// <summary>Mod 行的状态语义：启用=good、停用=bad；切换按钮文案跟着状态走。</summary>
public static class ModVisuals
{
    public static Visibility VisibleWhen(bool enabled) =>
        enabled ? Visibility.Visible : Visibility.Collapsed;

    public static Visibility HiddenWhen(bool enabled) =>
        enabled ? Visibility.Collapsed : Visibility.Visible;

    public static string ToggleLabel(bool enabled) => enabled ? "停用" : "启用";

    public static string ToggleName(string? name, bool enabled) =>
        (enabled ? "停用 " : "启用 ") + (string.IsNullOrWhiteSpace(name) ? "这个 Mod" : name);
}

/// <summary>
/// 页面级令牌取用：ThemeDictionaries 里的画刷在 C# 里必须按当前主题字典取，
/// 直接 <c>Application.Current.Resources[key]</c> 取不到；Soft 底色由 Tint 令牌色派生。
/// </summary>
internal static class PagePalette
{
    public static Brush ThemeBrush(string key)
    {
        var resources = Application.Current?.Resources;
        if (resources is not null)
        {
            if (resources.TryGetValue(key, out var direct) && direct is Brush directBrush)
                return directBrush;
            foreach (var themeKey in new[] { CurrentThemeKey, "Default" })
            {
                if (resources.ThemeDictionaries.TryGetValue(themeKey, out var dictionary)
                    && dictionary is ResourceDictionary theme
                    && theme.TryGetValue(key, out var themed)
                    && themed is Brush themedBrush)
                {
                    return themedBrush;
                }
            }
        }
        // t55：兜底不再硬编码 RGB，取当前主题 AppText2Color，再退系统灰
        foreach (var themeKey in new[] { CurrentThemeKey, "Default" })
        {
            if (resources?.ThemeDictionaries.TryGetValue(themeKey, out var dictionary) == true
                && dictionary is ResourceDictionary theme
                && theme.TryGetValue("AppText2Color", out var themedColor)
                && themedColor is Color fallbackColor)
            {
                return new SolidColorBrush(fallbackColor);
            }
        }
        return new SolidColorBrush(Microsoft.UI.Colors.Gray);
    }

    public static Brush SoftTint(string colorKey, byte alpha = 38)
    {
        if (Application.Current?.Resources.TryGetValue(colorKey, out var value) == true
            && value is Color color)
        {
            return new SolidColorBrush(Color.FromArgb(alpha, color.R, color.G, color.B));
        }
        // t55：兜底不再硬编码 RGB，从主题字典取 AppText2Color 派生 alpha，再退系统灰
        if (Application.Current?.Resources.ThemeDictionaries.TryGetValue(CurrentThemeKey, out var dictionary) == true
            && dictionary is ResourceDictionary theme
            && theme.TryGetValue("AppText2Color", out var themedColor)
            && themedColor is Color fallbackColor)
        {
            return new SolidColorBrush(Color.FromArgb(alpha, fallbackColor.R, fallbackColor.G, fallbackColor.B));
        }
        return new SolidColorBrush(Microsoft.UI.Colors.Gray);
    }

    private static string CurrentThemeKey
    {
        get
        {
            var theme = (App.MainWindow?.Content as FrameworkElement)?.ActualTheme
                        ?? ElementTheme.Default;
            if (theme == ElementTheme.Default)
            {
                theme = Application.Current?.RequestedTheme == ApplicationTheme.Light
                    ? ElementTheme.Light
                    : ElementTheme.Dark;
            }
            return theme == ElementTheme.Light ? "Light" : "Dark";
        }
    }
}
