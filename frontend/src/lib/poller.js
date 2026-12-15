// Gọi một hàm bất đồng bộ lặp lại theo chu kỳ, không bao giờ chạy chồng hai lượt.
// Tách khỏi React để test được bằng đồng hồ giả của Vitest.

export function createPoller({ task, intervalMs, onResult, timers = globalThis }) {
  let timer = null;
  let stopped = true;
  let running = false;
  let controller = null;

  async function tick() {
    if (stopped || running) return;
    running = true;
    controller = new AbortController();
    let result;
    try {
      result = { ok: true, value: await task({ signal: controller.signal }), at: new Date() };
    } catch (error) {
      result = { ok: false, error, at: new Date() };
    }
    try {
      // Đã stop trong lúc chờ (đổi tab, đổi cấu hình) thì bỏ kết quả cũ.
      if (!stopped && !controller.signal.aborted) onResult(result);
    } finally {
      running = false;
      controller = null;
      // Đếm chu kỳ từ lúc lượt trước xong, để backend chậm cũng không bị dồn yêu cầu.
      if (!stopped) timer = timers.setTimeout(tick, intervalMs);
    }
  }

  return {
    start() {
      if (!stopped) return;
      stopped = false;
      tick();
    },
    stop() {
      stopped = true;
      controller?.abort();
      if (timer !== null) timers.clearTimeout(timer);
      timer = null;
    },
    // Gọi ngay một lượt (nút "Làm mới"); bỏ qua nếu đang có lượt chạy.
    refresh() {
      if (stopped || running) return;
      if (timer !== null) timers.clearTimeout(timer);
      tick();
    },
  };
}

// Gộp kết quả mới vào trạng thái cũ: lỗi thì giữ dữ liệu tốt gần nhất để màn hình không trắng.
export function reducePollState(prev, result) {
  if (result.ok) return { data: result.value, error: null, updatedAt: result.at, loading: false };
  return { data: prev.data, error: result.error, updatedAt: prev.updatedAt, loading: false };
}
