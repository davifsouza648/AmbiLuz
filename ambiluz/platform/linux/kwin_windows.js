// Conta ao AmbiLuz quais janelas estão na tela. Carregado por windows.py, via kwin.py.
// @NAME@ é trocado pelo endereço D-Bus do AmbiLuz antes de carregar.
var timer = new QTimer();
timer.singleShot = true;
timer.interval = 80;   // junta mudanças próximas (arrastar uma janela gera dezenas)

function visible(w) {
    if (w.deleted || w.minimized || w.hidden || w.hiddenByShowDesktop || w.desktopWindow) return false;
    if (!w.onAllDesktops && w.desktops.length && w.desktops.indexOf(workspace.currentDesktop) < 0) return false;
    if (w.activities.length && w.activities.indexOf(workspace.currentActivity) < 0) return false;
    return w.opacity > 0.1;
}

function send() {
    var out = [], order = workspace.stackingOrder;   // de trás para frente
    for (var i = order.length - 1; i >= 0; i--) {
        var w = order[i];
        if (!visible(w)) continue;
        var c = w.clientGeometry, f = w.frameGeometry;
        out.push({id: String(w.internalId), app: String(w.resourceClass), title: String(w.caption),
                  normal: w.normalWindow, fullscreen: w.fullScreen, pid: w.pid,
                  client: [c.x, c.y, c.width, c.height], frame: [f.x, f.y, f.width, f.height]});
    }
    callDBus("@NAME@", "/local/ambiluz/app", "local.ambiluz.app", "WindowsChanged", JSON.stringify(out));
}

function changed() {
    if (!timer.active) timer.start();   // sem reiniciar: um título que muda sem parar não segura o envio
}

function watch(w) {
    if (w.desktopWindow) return;
    [w.captionChanged, w.clientGeometryChanged, w.frameGeometryChanged, w.fullScreenChanged, w.minimizedChanged,
     w.desktopsChanged, w.activitiesChanged, w.hiddenChanged, w.hiddenByShowDesktopChanged, w.opacityChanged,
     w.windowClassChanged, w.stackingOrderChanged].forEach(function (s) { if (s) s.connect(changed); });
}

timer.timeout.connect(send);
workspace.stackingOrder.forEach(watch);
workspace.windowAdded.connect(function (w) { watch(w); changed(); });
[workspace.windowRemoved, workspace.windowActivated, workspace.currentDesktopChanged,
 workspace.currentActivityChanged, workspace.screensChanged].forEach(function (s) { if (s) s.connect(changed); });
send();
