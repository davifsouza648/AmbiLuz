// Põe o painel do AmbiLuz encostado na barra do Plasma, em cima do ícone clicado.
// No Wayland só o KWin escolhe onde uma janela fica. Carregado por kwin.py, que preenche os valores abaixo.
var APP = "@APP@", TITLE = "@TITLE@";
var SHADOW = @SHADOW@;   // borda transparente em volta do painel, onde fica a sombra
var GAP = 4;             // distância até a barra e as bordas da tela
var NEAR = 90;           // o mouse a menos disto da borda da tela: está na barra

// A barra flutuante do Plasma é desenhada um pouco além do espaço que reserva: conta o desenho.
function freeOfBars(a, s) {
    var x0 = a.x, y0 = a.y, x1 = a.x + a.width, y1 = a.y + a.height;
    workspace.stackingOrder.forEach(function (w) {
        var f = w.frameGeometry;
        if (!w.dock || w.hidden || f.x >= s.x + s.width || f.x + f.width <= s.x
            || f.y >= s.y + s.height || f.y + f.height <= s.y) return;
        if (f.width > f.height) {
            if (y1 < s.y + s.height && f.y > s.y + s.height / 2) y1 = Math.min(y1, f.y);
            else if (y0 > s.y && f.y < s.y + s.height / 2) y0 = Math.max(y0, f.y + f.height);
        } else {
            if (x1 < s.x + s.width && f.x > s.x + s.width / 2) x1 = Math.min(x1, f.x);
            else if (x0 > s.x && f.x < s.x + s.width / 2) x0 = Math.max(x0, f.x + f.width);
        }
    });
    return {x: x0, y: y0, width: x1 - x0, height: y1 - y0};
}

function anchor() {
    var c = workspace.cursorPos, screen = workspace.screenAt(c) || workspace.activeScreen, s = screen.geometry;
    var a = workspace.clientArea(KWin.PlacementArea, screen, workspace.currentDesktop);
    a = freeOfBars(a, s);
    // de que lado está a barra: onde a área livre é menor que a tela
    var room = {bottom: s.y + s.height - a.y - a.height, top: a.y - s.y, left: a.x - s.x,
                right: s.x + s.width - a.x - a.width};
    var far = {bottom: s.y + s.height - c.y, top: c.y - s.y, left: c.x - s.x, right: s.x + s.width - c.x};
    var sides = ["bottom", "top", "left", "right"], side = "bottom", clicked = false;
    sides.forEach(function (k) { if (room[k] > room[side]) side = k; });
    var hidden = room[side] <= 0;    // barra que se esconde: não ocupa espaço
    sides.forEach(function (k) {     // aberto por um clique na barra?
        var limit = hidden ? NEAR : room[k];
        if (limit > 0 && far[k] <= limit && (!clicked || far[k] < far[side])) {
            side = k;
            clicked = true;
        }
    });
    return {area: a, side: side, x: clicked ? c.x : a.x + a.width, y: clicked ? c.y : a.y + a.height};
}

function place(w, at) {
    var a = at.area, f = w.frameGeometry, m = GAP - SHADOW;
    var x0 = a.x + m, x1 = a.x + a.width - f.width - m, y0 = a.y + m, y1 = a.y + a.height - f.height - m;
    var x = at.side === "left" ? x0 : at.side === "right" ? x1 : at.x - f.width / 2;
    var y = at.side === "top" ? y0 : at.side === "bottom" ? y1 : at.y - f.height / 2;
    x = Math.round(Math.max(x0, Math.min(x1, x)));
    y = Math.round(Math.max(y0, Math.min(y1, y)));
    if (x !== f.x || y !== f.y) w.frameGeometry = {x: x, y: y, width: f.width, height: f.height};
}

workspace.windowAdded.connect(function (w) {
    if (String(w.resourceClass) !== APP || String(w.caption) !== TITLE) return;
    var at = anchor(), size = "";
    w.skipTaskbar = w.skipPager = w.skipSwitcher = w.keepAbove = true;
    function moved() {   // o painel mudou de tamanho: continua encostado na barra
        var f = w.frameGeometry, now = f.width + "x" + f.height;
        if (now === size) return;
        size = now;
        place(w, at);
    }
    moved();
    w.frameGeometryChanged.connect(moved);
    workspace.activeWindow = w;   // com o foco, clicar fora fecha
});
