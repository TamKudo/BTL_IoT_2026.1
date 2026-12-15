import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createPoller, reducePollState } from './poller.js';

function deferred() {
  let resolve;
  const promise = new Promise((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

describe('createPoller', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('chạy ngay khi start rồi lặp theo chu kỳ', async () => {
    const task = vi.fn().mockResolvedValue('ok');
    const results = [];
    const poller = createPoller({ task, intervalMs: 5000, onResult: (r) => results.push(r) });

    poller.start();
    await vi.advanceTimersByTimeAsync(0);
    expect(task).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(5000);
    expect(task).toHaveBeenCalledTimes(2);
    expect(results.every((r) => r.ok && r.value === 'ok')).toBe(true);
    poller.stop();
  });

  it('không chạy chồng khi lượt trước còn chậm', async () => {
    const slow = deferred();
    const task = vi.fn().mockReturnValueOnce(slow.promise).mockResolvedValue('nhanh');
    const poller = createPoller({ task, intervalMs: 1000, onResult: () => {} });

    poller.start();
    await vi.advanceTimersByTimeAsync(10_000);
    poller.refresh();
    expect(task).toHaveBeenCalledTimes(1);

    slow.resolve('xong');
    await vi.advanceTimersByTimeAsync(0);
    await vi.advanceTimersByTimeAsync(1000);
    expect(task).toHaveBeenCalledTimes(2);
    poller.stop();
  });

  it('báo lỗi qua onResult và vẫn tiếp tục lặp', async () => {
    const task = vi.fn().mockRejectedValueOnce(new Error('mất mạng')).mockResolvedValue(1);
    const results = [];
    const poller = createPoller({ task, intervalMs: 1000, onResult: (r) => results.push(r) });

    poller.start();
    await vi.advanceTimersByTimeAsync(1000);

    expect(results[0].ok).toBe(false);
    expect(results[0].error.message).toBe('mất mạng');
    expect(results[1].ok).toBe(true);
    poller.stop();
  });

  it('stop thì dừng hẳn và bỏ kết quả của lượt đang chờ', async () => {
    const pending = deferred();
    const task = vi.fn().mockReturnValue(pending.promise);
    const onResult = vi.fn();
    const poller = createPoller({ task, intervalMs: 1000, onResult });

    poller.start();
    poller.stop();
    pending.resolve('muộn');
    await vi.advanceTimersByTimeAsync(5000);

    expect(onResult).not.toHaveBeenCalled();
    expect(task).toHaveBeenCalledTimes(1);
  });

  it('refresh gọi ngay một lượt mới', async () => {
    const task = vi.fn().mockResolvedValue(0);
    const poller = createPoller({ task, intervalMs: 60_000, onResult: () => {} });

    poller.start();
    await vi.advanceTimersByTimeAsync(0);
    poller.refresh();
    await vi.advanceTimersByTimeAsync(0);

    expect(task).toHaveBeenCalledTimes(2);
    poller.stop();
  });

  it('aborts pending reads on stop and never publishes a late result', async () => {
    const pending = deferred();
    let signal;
    const onResult = vi.fn();
    const poller = createPoller({ task: (options) => { signal = options.signal; return pending.promise; }, intervalMs: 1000, onResult });
    poller.start();
    expect(signal.aborted).toBe(false);
    poller.stop();
    expect(signal.aborted).toBe(true);
    pending.resolve('late');
    await vi.advanceTimersByTimeAsync(5000);
    expect(onResult).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe('reducePollState', () => {
  const at1 = new Date('2026-12-02T10:00:00Z');
  const at2 = new Date('2026-12-02T10:00:05Z');

  it('lỗi thì giữ dữ liệu và giờ cập nhật tốt gần nhất', () => {
    const good = reducePollState({}, { ok: true, value: ['N01'], at: at1 });
    const failed = reducePollState(good, { ok: false, error: new Error('x'), at: at2 });

    expect(failed.data).toEqual(['N01']);
    expect(failed.updatedAt).toBe(at1);
    expect(failed.error.message).toBe('x');
    expect(failed.loading).toBe(false);
  });

  it('thành công thì xóa lỗi cũ', () => {
    const state = reducePollState({ data: null, error: new Error('x') }, { ok: true, value: [], at: at2 });
    expect(state.error).toBeNull();
    expect(state.updatedAt).toBe(at2);
  });
});
