const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { flipFuses, FuseVersion, FuseV1Options } = require('@electron/fuses');

function walkFiles(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isSymbolicLink()) continue;
    if (entry.isDirectory()) {
      walkFiles(full, out);
    } else if (entry.isFile()) {
      out.push(full);
    }
  }
  return out;
}

function isMachO(filePath) {
  try {
    const fd = fs.openSync(filePath, 'r');
    const buf = Buffer.alloc(4);
    const n = fs.readSync(fd, buf, 0, 4, 0);
    fs.closeSync(fd);
    if (n < 4) return false;
    const magic = buf.readUInt32BE(0);
    return (
      magic === 0xfeedface ||
      magic === 0xfeedfacf ||
      magic === 0xcafebabe ||
      magic === 0xcffaedfe ||
      magic === 0xcefaedfe
    );
  } catch {
    return false;
  }
}

function signTarget(targetPath, identity, entitlementsPath) {
  const args = ['--force', '--sign', identity];
  if (identity !== '-') {
    args.push('--options', 'runtime', '--timestamp');
    if (entitlementsPath && fs.existsSync(entitlementsPath)) {
      args.push('--entitlements', entitlementsPath);
    }
  }
  args.push(targetPath);
  execFileSync('codesign', args, { stdio: 'inherit' });
}

exports.default = async function afterPack(context) {
  if (context.electronPlatformName !== 'darwin') return;

  const appName = `${context.packager.appInfo.productFilename}.app`;
  const appPath = path.join(context.appOutDir, appName);
  if (!fs.existsSync(appPath)) {
    throw new Error(`afterPack: expected app bundle at ${appPath}`);
  }

  const e2eFuses = process.env.VVC_E2E_FUSES === '1';
  console.log(`[afterPack] Flipping Electron fuses on ${appPath}${e2eFuses ? ' (E2E test variant: inspect enabled)' : ''}`);
  await flipFuses(appPath, {
    version: FuseVersion.V1,
    [FuseV1Options.RunAsNode]: false,
    [FuseV1Options.EnableNodeCliInspectArguments]: e2eFuses,
    [FuseV1Options.EnableNodeOptionsEnvironmentVariable]: false,
    [FuseV1Options.OnlyLoadAppFromAsar]: true,
    [FuseV1Options.EnableEmbeddedAsarIntegrityValidation]: true,
  });

  const signMode = process.env.VVC_SIGN_MODE || 'auto';
  const hasDevId = Boolean(process.env.CSC_LINK && process.env.CSC_KEY_PASSWORD && signMode !== 'never');
  const identity = hasDevId ? (process.env.VVC_CODESIGN_IDENTITY || 'Developer ID Application') : '-';
  const entitlements = path.resolve(__dirname, '..', '..', 'build', 'entitlements.mac.plist');

  if (identity === '-') {
    console.log('[afterPack] UNSIGNED BUILD (ad-hoc): recipients must right-click -> Open');
  } else {
    console.log('[afterPack] Signing inside-out with Developer ID + hardened runtime');
  }

  // 1. Sign all nested Mach-O binaries inside Contents/Resources and Contents/Frameworks (deepest first)
  const allFiles = walkFiles(appPath);
  const machos = allFiles.filter(isMachO);
  machos.sort((a, b) => b.split(path.sep).length - a.split(path.sep).length);

  for (const m of machos) {
    // Skip main executable; signed last with the .app bundle
    if (m.endsWith(path.join('Contents', 'MacOS', 'vvc'))) continue;
    signTarget(m, identity, hasDevId ? entitlements : null);
  }

  // 2. Sign nested .framework and .app helpers inside Contents/Frameworks
  const frameworksDir = path.join(appPath, 'Contents', 'Frameworks');
  if (fs.existsSync(frameworksDir)) {
    const entries = fs.readdirSync(frameworksDir).map((n) => path.join(frameworksDir, n));
    for (const fw of entries.filter((e) => e.endsWith('.framework'))) {
      signTarget(fw, identity, hasDevId ? entitlements : null);
    }
    for (const helper of entries.filter((e) => e.endsWith('.app'))) {
      signTarget(helper, identity, hasDevId ? entitlements : null);
    }
  }

  // 3. Finally sign the outer .app bundle
  signTarget(appPath, identity, hasDevId ? entitlements : null);
  console.log(`[afterPack] Inside-out signing complete for ${appPath}`);
};
