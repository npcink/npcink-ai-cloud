import assert from 'node:assert/strict';
import fs from 'node:fs';
import { fromFrontendRoot } from './_paths.mjs';

const read = path => fs.readFileSync(fromFrontendRoot(`src/${path}`), 'utf8');
const connect = read('components/portal/PortalSiteConnectPanel.tsx');
const boundary = read('components/portal/PortalSessionBoundary.tsx');
const client = read('lib/portal-client.ts');
assert.equal(fs.existsSync(fromFrontendRoot('src/lib/portal-customer-journey.ts')), false);
assert.doesNotMatch([client, connect, boundary].join('\n'), /customer-journey|CustomerJourney|recordPortalJourney/);
assert.match(connect, /window\.location\.assign\(response\.data\.redirect_url\)/);
assert.match(boundary, /secondFactor/);
console.log('[ok] Portal login and connection do not send customer journey events.');
