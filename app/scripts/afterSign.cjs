const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

exports.default = async function afterSign(context) {
  if (context.electronPlatformName !== 'darwin') return;

  const signMode = process.env.VVC_SIGN_MODE || 'auto';
  const hasDevId = Boolean(process.env.CSC_LINK && process.env.CSC_KEY_PASSWORD && signMode !== 'never');
  const hasNotary = Boolean(
    process.env.APPLE_ID && process.env.APPLE_APP_SPECIFIC_PASSWORD && process.env.APPLE_TEAM_ID,
  );

  if (!hasDevId || !hasNotary) {
    console.log('[afterSign] Skipping notarization (no Developer ID / Apple notary credentials in env).');
    return;
  }

  const appName = `${context.packager.appInfo.productFilename}.app`;
  const appPath = path.join(context.appOutDir, appName);
  const tmpZip = path.join(os.tmpdir(), `vvc-notarize-${Date.now()}.zip`);

  try {
    console.log('[afterSign] Creating temporary zip for notarization...');
    execFileSync('ditto', ['-c', '-k', '--keepParent', appPath, tmpZip], { stdio: 'inherit' });

    console.log('[afterSign] Submitting to Apple notarytool (--wait)...');
    execFileSync(
      'xcrun',
      [
        'notarytool',
        'submit',
        tmpZip,
        '--apple-id',
        process.env.APPLE_ID,
        '--password',
        process.env.APPLE_APP_SPECIFIC_PASSWORD,
        '--team-id',
        process.env.APPLE_TEAM_ID,
        '--wait',
      ],
      { stdio: 'inherit' },
    );

    console.log('[afterSign] Stapling notarization ticket...');
    execFileSync('xcrun', ['stapler', 'staple', appPath], { stdio: 'inherit' });
  } finally {
    fs.rmSync(tmpZip, { force: true });
  }
};
