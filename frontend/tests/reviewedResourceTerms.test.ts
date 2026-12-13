import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

test('reviewed data-use identities are unique and have an HTTPS reference', () => {
  const terms = JSON.parse(readFileSync(new URL('../src/components/reviewedResourceTerms.json', import.meta.url), 'utf8'));
  const keys = new Set<string>();
  for (const group of terms) {
    assert.match(group.url, /^https:\/\//);
    assert.ok(group.label);
    for (const identity of group.identities) {
      const [id, assembly, release] = identity;
      assert.ok(id && release && ['GRCh37', 'GRCh38', 'Independent'].includes(assembly));
      const key = JSON.stringify(identity);
      assert.ok(!keys.has(key), key);
      keys.add(key);
    }
  }
  assert.equal(keys.size, 58);
  assert.equal(terms.find(group => group.identities.some(([id]) => id === 'enhancerdb2')).label, 'No licence stated');
});
