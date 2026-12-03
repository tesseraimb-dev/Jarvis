import { useEffect } from 'react';
import { startPresence } from '../../lib/jarvis-presence';
import { watchAgentRequests } from '../../lib/fish-agent';

/** App-wide: opens the fish.audio conversation when "Jarvis" asks for it. */
export function AgentWatcher(): null {
  useEffect(() => {
    const stopPresence = startPresence();
    const stopWatch = watchAgentRequests();
    return () => {
      stopWatch();
      stopPresence();
    };
  }, []);
  return null;
}
