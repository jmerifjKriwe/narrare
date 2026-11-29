"""Record the session's real pointer and key caps inside the captured page.

The overlay is installed by ``page.add_init_script`` before any app code runs. It draws
only what happened: the pointer follows the real ``pointermove`` position, and a key cap
names a real named key for 900 ms. Printable characters are not shown, because typing is
already visible in the field.

Owner decision, 2026-11-28: the look is NEUTRAL — ink on paper, unobtrusive. The pointer
is a 24x24 CSS-pixel arrow (ink fill, paper stroke) and the key cap sits bottom centre
with paper at 96 % opacity and ink text. Both elements stay outside the app root and take
no pointer events, so a recorded click can never land on the overlay.
"""

OVERLAY_SCRIPT = """
(() => {
  if (window.top !== window.self) return;
  if (window.__nrrDemoOverlay) return;
  window.__nrrDemoOverlay = true;

  const INK = "#1E1B16";
  const SANS = 'system-ui, -apple-system, "Segoe UI", Arial, sans-serif';
  const Z = "2147483647";

  let pointer = null;
  let pointerSvg = null;
  let keycap = null;
  let x = 0;
  let y = 0;
  let keycapTimer = 0;

  const place = () => {
    if (pointer === null) return;
    pointer.style.transform = `translate(${x}px, ${y}px)`;
  };

  const install = () => {
    if (document.body === null) return;

    pointer = document.createElement("div");
    pointer.id = "nrr-demo-pointer";
    pointer.style.cssText =
      "position:fixed;left:0;top:0;width:24px;height:24px;margin:0;padding:0;" +
      "pointer-events:none;z-index:" + Z + ";transform-origin:0 0;opacity:0;" +
      "transition:none;will-change:transform;";
    pointer.innerHTML =
      '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" ' +
      'xmlns="http://www.w3.org/2000/svg" ' +
      'style="overflow:visible;transform-origin:0 0;transform:scale(1);' +
      'will-change:transform">' +
      '<path d="M0 0 L0 18 L4.5 13.5 L7.5 21 L10.5 19.5 L7.5 12 L15 12 Z" ' +
      'fill="#1E1B16" stroke="#F6F3ED" stroke-width="1.5" ' +
      'stroke-linejoin="round" stroke-linecap="round"/>' +
      "</svg>";
    pointerSvg = pointer.querySelector("svg");

    keycap = document.createElement("div");
    keycap.id = "nrr-demo-keycap";
    keycap.style.cssText =
      "position:fixed;left:50%;bottom:32px;transform:translateX(-50%) translateZ(0);" +
      "will-change:transform;" +
      "pointer-events:none;z-index:" + Z + ";opacity:0;transition:opacity 120ms;" +
      "background:rgba(246,243,237,0.96);color:" + INK + ";" +
      "font:22px/1.2 " + SANS + ";" +
      "border:1px solid rgba(30,27,22,0.35);border-radius:6px;padding:6px 10px;" +
      "white-space:nowrap;";

    document.body.appendChild(pointer);
    document.body.appendChild(keycap);

    const move = (event) => {
      x = event.clientX;
      y = event.clientY;
      pointer.style.opacity = "1";
      place();
    };

    const down = () => {
      if (pointerSvg === null) return;
      pointerSvg.style.transition = "none";
      pointerSvg.style.transform = "scale(0.88)";
      window.setTimeout(() => {
        pointerSvg.style.transition = "transform 80ms ease-out";
        pointerSvg.style.transform = "scale(1)";
      }, 160);
    };

    const keyName = (event) => {
      if (event.key === "Control") return "Ctrl";
      if (event.key === "Shift" || event.key === "Alt" || event.key === "Meta") {
        return event.key;
      }
      const modifiers = [];
      if (event.ctrlKey) modifiers.push("Ctrl");
      if (event.altKey) modifiers.push("Alt");
      if (event.shiftKey) modifiers.push("Shift");
      if (event.metaKey) modifiers.push("Meta");
      const printable = event.key.length === 1;
      const shortcut = event.ctrlKey || event.altKey || event.metaKey;
      if (printable && !shortcut) return null;
      const name = event.key === "Escape" ? "Esc" : event.key;
      if (modifiers.length === 0) return name;
      const shown = printable ? name.toUpperCase() : name;
      return modifiers.join("+") + "+" + shown;
    };

    const keyDown = (event) => {
      const name = keyName(event);
      if (name === null) return;
      keycap.textContent = name;
      keycap.style.opacity = "1";
      window.clearTimeout(keycapTimer);
      keycapTimer = window.setTimeout(() => {
        keycap.style.opacity = "0";
      }, 900);
    };

    window.addEventListener("pointermove", move, {capture: true, passive: true});
    window.addEventListener("pointerdown", down, {capture: true, passive: true});
    window.addEventListener("keydown", keyDown, {capture: true, passive: true});
  };

  if (document.body !== null) {
    install();
  } else {
    document.addEventListener("DOMContentLoaded", install, {once: true});
  }
})();
"""
