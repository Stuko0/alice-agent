import { useEffect, useMemo, useState } from "react";

import { api, type UpdateCheckResponse } from "@/lib/api";
import type { Translations } from "@/i18n/types";

/** Confirmation dialogs and version-check state for the sidebar system actions. */
export function useSystemActionsUI(t: Translations["status"]) {
  const [restartConfirmOpen, setRestartConfirmOpen] = useState(false);
  const [updateConfirmOpen, setUpdateConfirmOpen] = useState(false);
  const [updateConfirmInfo, setUpdateConfirmInfo] =
    useState<UpdateCheckResponse | null>(null);
  const [updateConfirmChecking, setUpdateConfirmChecking] = useState(false);

  useEffect(() => {
    if (!updateConfirmOpen) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- reset dialog state on close
      setUpdateConfirmInfo(null);
      return;
    }
    let cancelled = false;
    setUpdateConfirmChecking(true);
    api
      .checkAliceUpdate(false)
      .then((info) => {
        if (!cancelled) setUpdateConfirmInfo(info);
      })
      .catch(() => {
        if (!cancelled) setUpdateConfirmInfo(null);
      })
      .finally(() => {
        if (!cancelled) setUpdateConfirmChecking(false);
      });
    return () => {
      cancelled = true;
    };
  }, [updateConfirmOpen]);

  const updateConfirmDescription = useMemo(() => {
    if (updateConfirmInfo?.behind && updateConfirmInfo.behind > 0) {
      const cmd = updateConfirmInfo.update_command;
      const n = updateConfirmInfo.behind;
      return `This will run 'alice update' (${cmd}) and pull ${n} new commit${n === 1 ? "" : "s"}. The gateway restarts when the update finishes; the current session keeps its prompt cache until then.`;
    }
    const cmd = updateConfirmInfo?.update_command ?? "alice update";
    return (
      t.updateAliceConfirmMessage ??
      `This will run 'alice update' (${cmd}) and restart the gateway when it finishes.`
    );
  }, [t.updateAliceConfirmMessage, updateConfirmInfo]);

  return {
    restartConfirmOpen,
    setRestartConfirmOpen,
    updateConfirmOpen,
    setUpdateConfirmOpen,
    updateConfirmInfo,
    updateConfirmChecking,
    updateConfirmDescription,
  };
}
