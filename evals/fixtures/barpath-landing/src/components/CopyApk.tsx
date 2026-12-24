import { useState } from 'preact/hooks';

interface Props { url: string; label: string; copied: string }

export default function CopyApk({ url, label, copied }: Props) {
  const [done, setDone] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
      setDone(true);
      setTimeout(() => setDone(false), 2500);
    } catch {
      setDone(false);
    }
  }
  return (
    <div style={{ display: 'flex', gap: '12px', flexWrap: 'wrap', alignItems: 'center' }}>
      <a class="btn btn-primary" href={url} download>{label}</a>
      <button class="btn" type="button" onClick={copy}>{done ? copied : url}</button>
    </div>
  );
}
