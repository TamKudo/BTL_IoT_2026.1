import { useEffect, useRef, useState } from 'react';
import { createPoller, reducePollState } from './poller.js';

const INITIAL = { data: null, error: null, updatedAt: null, loading: true };

// Hook React bọc createPoller. `task` đổi thì poller khởi động lại.
export function usePolling(task, intervalMs) {
  const [state, setState] = useState(INITIAL);
  const pollerRef = useRef(null);

  useEffect(() => {
    setState(INITIAL);
    const poller = createPoller({
      task,
      intervalMs,
      onResult: (result) => setState((prev) => reducePollState(prev, result)),
    });
    pollerRef.current = poller;
    poller.start();
    return () => poller.stop();
  }, [task, intervalMs]);

  return { ...state, refresh: () => pollerRef.current?.refresh() };
}
