import { expect, it, vi } from 'vitest';
import type { ApplyRequest } from '#lib/sidecar/api.gen.js';
import { File } from './entry.svelte.js';

const apply = vi.hoisted(() => vi.fn());
vi.mock('#lib/sidecar/api-v2.js', () => ({ applyMasking: apply }));

it('refreshes an unchanged preview once when the sidecar restarts', async () => {
	const file = new File({ id: 'j-1', name: 'Beispiel.pdf', format: 'pdf', size_bytes: 123 });
	const request: ApplyRequest = {
		masking: { method: 'reversible', style: 'codes', categories: ['names'], anonymize: false }
	};
	const job = { request, key: JSON.stringify(request) };
	apply.mockResolvedValueOnce({ text: 'vorher' }).mockResolvedValueOnce({ text: 'nachher' });
	for (const generation of [1, 1, 2, 2]) {
		file.places({ ...job, connection: { base_url: 'unname-api://localhost', generation } });
		await file.queue.flush();
	}
	expect(apply).toHaveBeenCalledTimes(2);
	expect(file.result?.text).toBe('nachher');
});
