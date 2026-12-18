const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');

const file = path.join(__dirname, '../src/features/user/compose/utils/jobRecovery.ts');
const compiled = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
});
const mod = { exports: {} };
vm.runInNewContext(compiled.outputText, { module: mod, exports: mod.exports, TypeError, setTimeout });
const { submitWithRecovery } = mod.exports;
const wait = async () => {};

test('a successful submission needs no recovery reads', async () => {
  const result = await submitWithRecovery({
    submit: async () => ({ id: 'lyrics-1' }),
    read: async () => assert.fail('unexpected recovery'),
    accepted: () => true, wait,
  });
  assert.equal(result.id, 'lyrics-1');
});

test('a lost response recovers the generated lyrics without submitting twice', async () => {
  let submissions = 0;
  let reads = 0;
  const result = await submitWithRecovery({
    submit: async () => { submissions++; throw new TypeError('Failed to fetch'); },
    read: async () => {
      if (++reads === 1) throw new TypeError('Failed to fetch');
      return { lyrics_text: '[Verse]\nA song about coming home', job: 'lyrics-1' };
    },
    accepted: item => item.job === 'lyrics-1', wait,
  });
  assert.equal(submissions, 1);
  assert.equal(reads, 2);
  assert.match(result.lyrics_text, /coming home/);
});

test('an old job is ignored while waiting for a newly submitted audio job', async () => {
  let reads = 0;
  const result = await submitWithRecovery({
    submit: async () => { throw { status: 530 }; },
    read: async () => ({ job: ++reads < 3 ? 'old-lyrics' : 'new-audio' }),
    accepted: item => item.job === 'new-audio', wait,
  });
  assert.equal(result.job, 'new-audio');
  assert.equal(reads, 3);
});

test('insufficient credit and validation errors are surfaced without recovery or retry', async () => {
  for (const status of [400, 401, 402, 409, 422]) {
    const error = { status };
    await assert.rejects(submitWithRecovery({
      submit: async () => { throw error; },
      read: async () => assert.fail('unexpected recovery'),
      accepted: () => true, wait,
    }), thrown => thrown === error);
  }
});

test('an offline server produces a useful message and never repeats the paid POST', async () => {
  let submissions = 0;
  let reads = 0;
  await assert.rejects(submitWithRecovery({
    submit: async () => { submissions++; throw new TypeError('Failed to fetch'); },
    read: async () => { reads++; throw new TypeError('Failed to fetch'); },
    accepted: () => true, wait,
  }), error => error.message !== 'Failed to fetch' && error.message.includes('tiếp nhận'));
  assert.equal(submissions, 1);
  assert.equal(reads, 5);
});

test('authorization failure during recovery stops further polling', async () => {
  let reads = 0;
  const error = { status: 401 };
  await assert.rejects(submitWithRecovery({
    submit: async () => { throw new TypeError('Failed to fetch'); },
    read: async () => { reads++; throw error; },
    accepted: () => true, wait,
  }), thrown => thrown === error);
  assert.equal(reads, 1);
});
