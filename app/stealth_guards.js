/*
 * Forage stealth guards.
 *
 * Injected at document start (scrapling `init_script`, Playwright
 * `add_init_script`) into every page and iframe. Each block is defensive: a
 * failure here must never break the page being rendered.
 *
 * 1. WebGL renderer. Headless Chromium falls back to SwiftShader, a software
 *    rasterizer whose UNMASKED_RENDERER string ("SwiftShader Device
 *    (Subzero)") is one of the loudest automation signals left. It is replaced
 *    with a GPU string that agrees with the rest of the fingerprint (Linux,
 *    ANGLE over Mesa).
 *
 * 2. navigator.userAgentData.brands. Stock Chromium advertises only
 *    "Chromium" + the grease brand; real Chrome also carries "Google Chrome"
 *    at the UA's major version. A UA that says Chrome while UA-CH omits the
 *    Chrome brand is a mismatch detectors look for.
 */
(() => {
  'use strict';

  const PATCHED_FUNCS = new WeakSet();
  const TO_STRING = Function.prototype.toString;

  const asNative = (fn, name) => {
    try {
      Object.defineProperty(fn, '__forgeName', { value: name, configurable: true });
      PATCHED_FUNCS.add(fn);
    } catch (_) { /* ignore */ }
    return fn;
  };

  // Reports patched functions as [native code] so toString() checks stay quiet.
  try {
    const proxied = new Proxy(TO_STRING, {
      apply(target, thisArg, args) {
        try {
          const fn = thisArg && typeof thisArg === 'function' ? thisArg
            : (args.length && typeof args[0] === 'function' ? args[0] : null);
          if (fn && PATCHED_FUNCS.has(fn)) {
            const name = fn.__forgeName || '';
            return 'function ' + name + '() { [native code] }';
          }
        } catch (_) { /* fall through */ }
        return Reflect.apply(target, thisArg, args);
      },
    });
    Object.defineProperty(Function.prototype, 'toString', {
      value: proxied, writable: true, configurable: true,
    });
  } catch (_) { /* ignore */ }

  // --- 1. WebGL ---------------------------------------------------------
  const GPU_VENDOR = 'Google Inc. (Intel)';
  const GPU_RENDERER =
    'ANGLE (Intel, Mesa Intel(R) UHD Graphics 620 (KBL GT2), ' +
    'OpenGL 4.6 (Core Profile) Mesa 23.2.1)';
  const UNMASKED_VENDOR = 0x9245;   // 37445
  const UNMASKED_RENDERER = 0x9246; // 37446
  const GL_VENDOR = 0x1F00;         // 7936
  const GL_RENDERER = 0x1F01;       // 7937

  const patchGL = (proto) => {
    const original = proto && proto.getParameter;
    if (typeof original !== 'function') return;
    const patched = function getParameter(parameter) {
      if (parameter === UNMASKED_VENDOR) return GPU_VENDOR;
      if (parameter === UNMASKED_RENDERER) return GPU_RENDERER;
      // The masked pair must stay the generic strings Chrome reports, never
      // leak the real rasterizer through the unmasked path only.
      if (parameter === GL_VENDOR) return 'WebKit';
      if (parameter === GL_RENDERER) return 'WebKit WebGL';
      return original.apply(this, arguments);
    };
    asNative(patched, 'getParameter');
    try {
      Object.defineProperty(proto, 'getParameter', {
        value: patched, writable: true, configurable: true,
      });
    } catch (_) { /* ignore */ }
  };

  try {
    patchGL(window.WebGLRenderingContext && WebGLRenderingContext.prototype);
    patchGL(window.WebGL2RenderingContext && WebGL2RenderingContext.prototype);
  } catch (_) { /* ignore */ }

  // --- 2. navigator.userAgentData --------------------------------------
  try {
    const ua = navigator.userAgent || '';
    const match = ua.match(/Chrome\/([\d.]+)/);
    const fullVersion = match ? match[1] : null;
    const major = fullVersion ? fullVersion.split('.')[0] : null;
    const uaData = navigator.userAgentData;

    if (uaData && major && typeof uaData.getHighEntropyValues === 'function') {
      const brands = (uaData.brands || [])
        .filter((entry) => !/headless/i.test(entry.brand))
        .map((entry) => ({
          brand: entry.brand,
          version: entry.brand.indexOf('Chromium') === 0 ? major : entry.version,
        }));
      if (!brands.some((entry) => entry.brand === 'Google Chrome')) {
        brands.unshift({ brand: 'Google Chrome', version: major });
      }

      const originalHighEntropy = uaData.getHighEntropyValues.bind(uaData);
      const fake = Object.create(Object.getPrototypeOf(uaData));

      const getHighEntropyValues = function getHighEntropyValues(hints) {
        return originalHighEntropy(hints).then((values) => {
          values.brands = brands;
          values.fullVersionList = brands.map((entry) => ({
            brand: entry.brand,
            // Chrome reports the full build for its own brands and keeps the
            // grease entry at whatever it was.
            version: entry.brand === 'Google Chrome' || entry.brand === 'Chromium'
              ? fullVersion
              : entry.version,
          }));
          values.uaFullVersion = fullVersion;
          return values;
        });
      };
      asNative(getHighEntropyValues, 'getHighEntropyValues');

      Object.defineProperties(fake, {
        brands: { get: () => brands, enumerable: true, configurable: true },
        mobile: { get: () => uaData.mobile, enumerable: true, configurable: true },
        platform: { get: () => uaData.platform, enumerable: true, configurable: true },
        getHighEntropyValues: {
          value: getHighEntropyValues, writable: true, configurable: true,
        },
        toJSON: {
          value: function toJSON() {
            return { brands: brands, mobile: uaData.mobile, platform: uaData.platform };
          },
          writable: true, configurable: true,
        },
      });

      const desc = Object.getOwnPropertyDescriptor(
        Object.getPrototypeOf(navigator), 'userAgentData');
      const getter = asNative(function userAgentData() { return fake; }, 'userAgentData');
      Object.defineProperty(Object.getPrototypeOf(navigator), 'userAgentData', {
        get: getter,
        enumerable: desc ? desc.enumerable : true,
        configurable: true,
      });
    }
  } catch (_) { /* ignore */ }
})();
