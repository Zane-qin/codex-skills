#!/usr/bin/env node
// Merge generated character atlas anchors/special points into repo pet-atlas-meta.js (or remove characters).
// Usage:
//   node merge_pet_meta.mjs --meta <path/to/pet-atlas-meta.js> --add <build1.json> [<build2.json> ...]
//   node merge_pet_meta.mjs --meta <path/to/pet-atlas-meta.js> --remove <id1,id2>
import fs from 'node:fs';
import { pathToFileURL } from 'node:url';

const argv = process.argv.slice(2);
function argValues(flag, multi = false) {
  const out = [];
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] !== flag) continue;
    let j = i + 1;
    while (j < argv.length && !argv[j].startsWith('--')) {
      out.push(argv[j]);
      j++;
      if (!multi) break;
    }
    i = j - 1;
  }
  return out;
}

const metaArgs = argValues('--meta');
if (metaArgs.length !== 1) {
  console.error('Usage: node merge_pet_meta.mjs --meta <pet-atlas-meta.js> [--add a.json b.json] [--remove id1,id2]');
  process.exit(1);
}
const metaPath = metaArgs[0];
const addFiles = argValues('--add', true);
const removeIds = argValues('--remove', true).flatMap(s => s.split(',')).map(s => s.trim()).filter(Boolean);
if (!addFiles.length && !removeIds.length) {
  console.error('Nothing to do: pass --add and/or --remove');
  process.exit(1);
}

const mod = await import(pathToFileURL(metaPath).href + '?t=' + Date.now());
const anchors = { ...(mod.POSE_ANCHORS || {}) };
const special = { ...(mod.SPECIAL_POINTS || {}) };
const poses = mod.ATLAS_POSES;
if (!Array.isArray(poses) || poses.length !== 32) throw new Error('Expected existing ATLAS_POSES length 32 in ' + metaPath);

for (const id of removeIds) {
  delete anchors[id];
  delete special[id];
}

for (const file of addFiles) {
  const data = JSON.parse(fs.readFileSync(file, 'utf8'));
  const id = data.id;
  if (!id || typeof id !== 'string') throw new Error('Build JSON missing string id: ' + file);
  if (!data.anchors || typeof data.anchors !== 'object') throw new Error('Build JSON missing anchors: ' + file);
  if (data.poseOrder && JSON.stringify(data.poseOrder) !== JSON.stringify(poses)) {
    throw new Error('Pose order mismatch for ' + id + ' — rebuild with matching ATLAS_POSES');
  }
  anchors[id] = data.anchors;
  if (data.special && Object.keys(data.special).length) special[id] = data.special;
  else delete special[id];
}

const index = {};
poses.forEach((name, i) => { index[name] = i; });
const out =
  '// Auto-generated sprite atlas metadata. Pure ESM.\n' +
  'export const ATLAS_COLS = ' + (mod.ATLAS_COLS || 4) + ';\n' +
  'export const ATLAS_ROWS = ' + (mod.ATLAS_ROWS || 8) + ';\n' +
  'export const ATLAS_POSES = ' + JSON.stringify(poses) + ';\n' +
  'export const ATLAS_INDEX = ' + JSON.stringify(index) + ';\n' +
  'export const POSE_ANCHORS = ' + JSON.stringify(anchors, null, 2) + ';\n' +
  'export const SPECIAL_POINTS = ' + JSON.stringify(special, null, 2) + ';\n';

fs.writeFileSync(metaPath, out, 'utf8');
console.log('Updated ' + metaPath + ' | characters:', Object.keys(anchors).join(','), '| special keys:', Object.keys(special).join(','));
