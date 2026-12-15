import { useEffect, useState } from 'react';

export function useNodes(api, homeId) {
  const [nodes, setNodes] = useState({ items: [], error: null });
  useEffect(() => {
    const controller = new AbortController();
    api
      .listNodes(homeId, { signal: controller.signal })
      .then((r) => !controller.signal.aborted && setNodes({ items: r.items, error: null }))
      .catch((error) => !controller.signal.aborted && setNodes({ items: [], error }));
    return () => {
      controller.abort();
    };
  }, [api, homeId]);
  return nodes;
}

export { HistoryExplorer as History } from './HistoryExplorer.jsx';
