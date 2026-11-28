// scripts/stealth_utils.mjs
// Phase 3A — Shared stealth layer for NTTM remote runners (fetcher.yml + daemon.yml).
// Provides a version-consistent, randomized browser profile and a comprehensive
// anti-bot masking init script, replacing the duplicated hardcoded blocks that
// previously lived inside remote_runner.mjs and daemon_runner.mjs.

import crypto from 'node:crypto';

// Windows is the most credible desktop platform claim; NT 10.0 covers Win10/11.
const PLATFORMS = ['Windows NT 10.0; Win64; x64'];

// Common desktop resolutions seen in real-world traffic.
const DESKTOP_VIEWPORTS = [
  { width: 1366, height: 768 },
  { width: 1440, height: 900 },
  { width: 1536, height: 864 },
  { width: 1600, height: 900 },
  { width: 1920, height: 1080 },
  { width: 2560, height: 1440 }
];

// Credible GPU vendor/renderer pairs for the WebGL fingerprint (vendor = 37445, renderer = 37446).
const GPU_PROFILES = [
  { vendor: 'Google Inc. (NVIDIA)', renderer: 'ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 Direct3D11 vs_5_0 ps_5_0, D3D11)' },
  { vendor: 'Google Inc. (NVIDIA)', renderer: 'ANGLE (NVIDIA, NVIDIA GeForce GTX 1650 Direct3D11 vs_5_0 ps_5_0, D3D11)' },
  { vendor: 'Google Inc. (AMD)', renderer: 'ANGLE (AMD, AMD Radeon RX 6600 Direct3D11 vs_5_0 ps_5_0, D3D11)' },
  { vendor: 'Google Inc. (Intel)', renderer: 'ANGLE (Intel, Intel(R) UHD Graphics 630 Direct3D11 vs_5_0 ps_5_0, D3D11)' }
];

// US timezones keep the en-US locale consistent while diversifying the runner.
const TIMEZONES = ['America/New_York', 'America/Chicago', 'America/Denver', 'America/Los_Angeles'];

function pick(arr) {
  return arr[crypto.randomInt(arr.length)];
}

/**
 * Builds a randomized but internally-consistent browser profile.
 * The Chrome major version is taken from the ACTUAL bundled Chromium so that
 * navigator.userAgentData, Sec-Ch-Ua and the UA string can never disagree.
 */
export function createProfile(browserVersion) {
  const major = parseInt(String(browserVersion || '').split('.')[0], 10) || 131;
  return {
    chromeMajor: major,
    platform: pick(PLATFORMS),
    viewport: pick(DESKTOP_VIEWPORTS),
    gpu: pick(GPU_PROFILES),
    cores: pick([4, 6, 8, 12, 16]),
    deviceMemory: pick([4, 8]),
    timezone: pick(TIMEZONES),
    locale: 'en-US'
  };
}

/** Standalone UA string builder (used for non-browser fetches like the image sweeper). */
export function profileUserAgent(profile) {
  const m = (profile && profile.chromeMajor) || 131;
  const platform = (profile && profile.platform) || PLATFORMS[0];
  return `Mozilla/5.0 (${platform}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/${m}.0.0.0 Safari/537.36`;
}

/**
 * Builds Playwright context options from a profile created by createProfile().
 * The envelope viewport is intentionally ignored: randomizing the desktop
 * resolution per request is a stronger anti-fingerprint signal.
 */
export function buildContextOptions(profile, { custom_headers = {} } = {}) {
  const m = profile.chromeMajor;
  return {
    viewport: { width: profile.viewport.width, height: profile.viewport.height },
    userAgent: profileUserAgent(profile),
    locale: profile.locale,
    timezoneId: profile.timezone,
    extraHTTPHeaders: {
      'Accept-Language': 'en-US,en;q=0.9,fa;q=0.8',
      'Sec-Ch-Ua': `"Google Chrome";v="${m}", "Chromium";v="${m}", "Not_A Brand";v="24"`,
      'Sec-Ch-Ua-Mobile': '?0',
      'Sec-Ch-Ua-Platform': '"Windows"',
      ...custom_headers
    },
    acceptDownloads: true
  };
}

/**
 * Applies the comprehensive anti-bot masking init scripts to a browser context.
 * Every patch is failure-safe (try/catch) so a broken spoof never breaks a fetch.
 */
export async function applyStealth(context, profile = null) {
  const cfg = {
    gpu: (profile && profile.gpu) || GPU_PROFILES[0],
    cores: (profile && profile.cores) || 8,
    deviceMemory: (profile && profile.deviceMemory) || 8,
    viewport: (profile && profile.viewport) || { width: 1920, height: 1080 }
  };

  await context.addInitScript((c) => {
    try {
      Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
      delete Object.getPrototypeOf(navigator).webdriver;
    } catch (e) {}

    try {
      if (!window.chrome) {
        window.chrome = {};
      }
      window.chrome.app = {
        isInstalled: false,
        InstallState: { DISABLED: 'disabled', INSTALLED: 'installed', NOT_INSTALLED: 'not_installed' },
        RunningState: { CANNOT_RUN: 'cannot_run', READY_TO_RUN: 'ready_to_run', RUNNING: 'running' }
      };
      window.chrome.runtime = {
        OnInstalledReason: { CHROME_UPDATE: 'chrome_update', INSTALL: 'install', SHARED_MODULE_UPDATE: 'shared_module_update', UPDATE: 'update' },
        OnRestartRequiredReason: { APP_UPDATE: 'app_update', OS_UPDATE: 'os_update', PERIODIC: 'periodic' },
        PlatformArch: { ARM: 'arm', ARM64: 'arm64', MIPS: 'mips', MIPS64: 'mips64', X86_32: 'x86-32', X86_64: 'x86-64' },
        PlatformNaclArch: { ARM: 'arm', MIPS: 'mips', MIPS64: 'mips64', X86_32: 'x86-32', X86_64: 'x86-64' },
        PlatformOs: { ANDROID: 'android', CROS: 'cros', LINUX: 'linux', MAC: 'mac', OPENBSD: 'openbsd', WIN: 'win' },
        RequestUpdateCheckStatus: { NO_UPDATE: 'no_update', THROTTLED: 'throttled', UPDATE_AVAILABLE: 'update_available' }
      };
      window.chrome.csi = () => ({
        startE: Date.now(),
        onloadT: Date.now(),
        pageT: 500 + Math.random() * 3000,
        tran: 15
      });
      window.chrome.loadTimes = () => {
        const now = Date.now() / 1000;
        return {
          requestTime: now, startLoadTime: now, commitLoadTime: now,
          finishDocumentLoadTime: now, finishLoadTime: now,
          firstPaintTime: now, firstPaintAfterLoadTime: 0,
          navigationType: 'Other', wasFetchedViaSpdy: false,
          wasNpnNegotiated: true, npnNegotiatedProtocol: 'h2',
          wasAlternateProtocolAvailable: false, connectionInfo: 'h2'
        };
      };
    } catch (e) {}

    try {
      const fakePlugins = [
        { name: 'PDF Viewer', filename: 'internal-pdf-viewer', description: 'Portable Document Format' },
        { name: 'Chrome PDF Viewer', filename: 'internal-pdf-viewer', description: 'Portable Document Format' },
        { name: 'Chromium PDF Viewer', filename: 'internal-pdf-viewer', description: 'Portable Document Format' }
      ];
      Object.defineProperty(navigator, 'plugins', { get: () => fakePlugins });
      Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en', 'fa'] });
    } catch (e) {}

    try {
      const patchGetParameter = (proto) => {
        const orig = proto.getParameter;
        proto.getParameter = function (parameter) {
          if (parameter === 37445) return c.gpu.vendor;
          if (parameter === 37446) return c.gpu.renderer;
          return orig.apply(this, [parameter]);
        };
      };
      if (typeof WebGLRenderingContext !== 'undefined') patchGetParameter(WebGLRenderingContext.prototype);
      if (typeof WebGL2RenderingContext !== 'undefined') patchGetParameter(WebGL2RenderingContext.prototype);
    } catch (e) {}

    try {
      const origQuery = window.navigator.permissions.query;
      window.navigator.permissions.query = (parameters) =>
        parameters.name === 'notifications'
          ? Promise.resolve({ state: Notification.permission })
          : origQuery(parameters);
    } catch (e) {}

    // Hardware & memory fingerprint consistency
    try {
      Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => c.cores });
      Object.defineProperty(navigator, 'deviceMemory', { get: () => c.deviceMemory });
      Object.defineProperty(navigator, 'platform', { get: () => 'Win32' });
    } catch (e) {}

    // userAgentData high-entropy hints must agree with the claimed Windows UA
    try {
      if (navigator.userAgentData && typeof navigator.userAgentData.getHighEntropyValues === 'function') {
        const origGet = navigator.userAgentData.getHighEntropyValues.bind(navigator.userAgentData);
        navigator.userAgentData.getHighEntropyValues = async (hints) => {
          const values = await origGet(hints);
          if (hints.includes('platform')) values.platform = 'Windows';
          if (hints.includes('platformVersion')) values.platformVersion = '10.0.0';
          if (hints.includes('architecture')) values.architecture = 'x86';
          if (hints.includes('bitness')) values.bitness = '64';
          return values;
        };
      }
    } catch (e) {}

    // Window chrome dimensions consistent with the spoofed viewport
    try {
      Object.defineProperty(window, 'outerWidth', { get: () => c.viewport.width });
      Object.defineProperty(window, 'outerHeight', { get: () => c.viewport.height });
    } catch (e) {}
  }, cfg);
}
