import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { Alert, Button, Modal } from 'antd';
import { api as call } from './api';
import './appearance.css';

const colors = {
  pine: ['#426c60', '#34584e', '#2d473f', '#3b574f', '#263c35', '#586861', '#f6f8f7', '#e8f0ec', '#e5ece9', '#dce4df', '#e7f0ec', '#bdd2c9', '#65857b', '#afd3c6'],
  blue: ['#4a6789', '#3b5370', '#30445d', '#40546d', '#273a51', '#55677c', '#f6f8fa', '#e9eff6', '#e4ecf4', '#dbe2ec', '#e8eff8', '#c0d1e5', '#687e9a', '#b3cbe8'],
  plum: ['#705d83', '#57486a', '#4b405c', '#5d506e', '#393245', '#685f76', '#f8f7fa', '#f0ecf4', '#eae6ef', '#e3dee9', '#f3eef8', '#d8cce3', '#8a7e99', '#d9c6e7'],
  teal: ['#376e73', '#305a5f', '#274448', '#2d5458', '#233a3d', '#5a696a', '#f6f9f9', '#e9eff0', '#e1e9ea', '#d5e1e2', '#edf2f2', '#bfd1d2', '#5d8a8e', '#a1bbbd'],
  slate: ['#576777', '#485562', '#38414a', '#434f5a', '#30373f', '#63676b', '#f8f8f9', '#edeef0', '#e6e8eb', '#dcdfe2', '#f0f1f3', '#c9ced3', '#778491', '#b0b8bf'],
  indigo: ['#565f8c', '#484f72', '#373d55', '#424969', '#303447', '#626571', '#f8f8fa', '#ecedf2', '#e6e7ee', '#dcdde7', '#f0f1f5', '#c9ccda', '#767da2', '#b0b4c9'],
  clay: ['#895c47', '#6f4d3d', '#513b31', '#664739', '#43332c', '#71645e', '#faf8f7', '#f2edeb', '#ede7e3', '#e6ddd8', '#f4f0ee', '#d9cbc4', '#9f7b6a', '#c8b2a9'],
  rose: ['#8b5364', '#704653', '#523740', '#67414d', '#443037', '#716166', '#faf7f8', '#f2ecee', '#eee5e8', '#e7dbde', '#f5f0f1', '#dac8cd', '#a17481', '#c8aeb6'],
  olive: ['#626c43', '#51593a', '#3d432f', '#4b5237', '#34392b', '#66685d', '#f8f9f7', '#eeefea', '#e7e9e3', '#dee0d8', '#f1f2ee', '#cdd0c3', '#808867', '#b5baa7']
} as const;
type Preset = keyof typeof colors;
type Theme = Preset | `#${string}`;

function isCustom(value: Theme): value is `#${string}` {
  return /^#[0-9a-fA-F]{6}$/.test(value);
}

// Keep the selected swatch intact. Darken only the derived UI colors for white text.
function paletteFor(value: Theme) {
  if (!isCustom(value)) return colors[value];
  let rgb = [1, 3, 5].map(i => parseInt(value.slice(i, i + 2), 16));
  function luminance() {
    const [r, g, b] = rgb.map(channel => {
      const x = channel / 255;
      return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  }
  while (luminance() > 1.05 / 4.5 - 0.05) rgb = rgb.map(c => Math.floor(c * 95 / 100));
  const mix = (other: number, percent: number) => '#' + rgb.map(c =>
    Math.round((c * (100 - percent) + other * percent) / 100).toString(16).padStart(2, '0')
  ).join('');
  return [
    mix(0, 0), mix(0, 20), mix(24, 49), mix(24, 31), mix(24, 64), mix(96, 78),
    mix(255, 96), mix(255, 89), mix(255, 85), mix(255, 79), mix(255, 91),
    mix(255, 68), mix(255, 19), mix(255, 53),
  ];
}

const defaultTheme: Theme = 'blue';
const properties = 'primary hover panel selected ink muted canvas tint highlight border pale line accent indicator'.split(' ');
const names: Record<Preset, string> = {
  pine: '松绿', blue: '雾蓝', plum: '藤紫', teal: '湖青', slate: '岩灰', indigo: '靛蓝', clay: '陶棕', rose: '藕红', olive: '橄榄绿',
};

const Appearance = createContext<{
  saved: Theme;
  preview: (value?: Theme) => void;
  save: (value: Theme) => Promise<void>;
  reload: () => void;
  ready: boolean;
  failed: boolean;
} | null>(null);

export function ConsoleTheme({ children }: { children: (palette: readonly string[]) => ReactNode }) {
  const [saved, setSaved] = useState<Theme>(defaultTheme);
  const [draft, preview] = useState<Theme>();
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const revision = useRef(0);
  const writing = useRef(false);
  const palette = paletteFor(draft ?? saved);

  useLayoutEffect(() => {
    properties.forEach((key, i) => document.documentElement.style.setProperty('--console-' + key, palette[i]));
  }, [palette]);

  async function reload() {
    if (writing.current) return;
    const current = ++revision.current;
    try {
      const { data } = await call<{ data: { theme: Theme } }>('/appearance');
      if (revision.current !== current) return;
      if (!Object.hasOwn(colors, data.theme) && !isCustom(data.theme)) throw new Error();
      setSaved(data.theme);
      setReady(true);
      setFailed(false);
    } catch {
      if (revision.current === current) setFailed(true);
    }
  }

  useEffect(() => {
    void reload();
    window.addEventListener('focus', reload);
    return () => {
      revision.current++;
      window.removeEventListener('focus', reload);
    };
  }, []);

  async function save(theme: Theme) {
    writing.current = true;
    revision.current++;
    try {
      const { data } = await call<{ data: { theme: Theme } }>('/appearance', 'POST', { theme });
      if (data.theme !== theme) throw new Error('未能确认保存结果，请重新读取');
      setSaved(theme);
    } finally {
      writing.current = false;
    }
  }

  return <Appearance.Provider value={{ saved, preview, save, reload, ready, failed }}>
    {children(palette)}
  </Appearance.Provider>;
}

export function ThemeButton() {
  const { saved, preview, save, reload, ready, failed } = useContext(Appearance)!;
  const [choice, choose] = useState<Theme>();
  const current = choice ?? saved;
  const custom = isCustom(current);
  const swatch = custom ? current : colors[current][0];
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => () => preview(undefined), [preview]);

  function select(value?: Theme) {
    setError('');
    choose(value);
    preview(value);
  }
  async function submit() {
    if (!choice || busy) return;
    setBusy(true);
    try {
      await save(choice);
      select();
    } catch (e) {
      setError(e instanceof Error ? e.message : '保存失败，请重试');
    } finally {
      setBusy(false);
    }
  }

  return <>
    <button type="button" className="ghost theme-trigger" onClick={() => { select(saved); reload(); }}>
      <span aria-hidden="true" />主题色
    </button>
    <Modal title="后台主题色" width={444} open={choice !== undefined}
      onCancel={() => { if (!busy) select(); }} closable={!busy} keyboard={!busy}
      footer={<div className="theme-actions">
        <Button type="link" disabled={busy || choice === defaultTheme} onClick={() => select(defaultTheme)}>恢复默认</Button>
        <Button disabled={busy} onClick={() => select()}>取消</Button>
        <Button type="primary" disabled={!ready || failed || choice === saved} loading={busy} onClick={submit}>保存</Button>
      </div>}>
      <p className="theme-hint">选色即可预览。保存后，配额管理后台及其登录页对所有人使用该颜色。</p>
      <div role="radiogroup" aria-label="主题色" className="theme-grid">
        {(Object.keys(colors) as Preset[]).map(key =>
          <label key={key} className={choice === key ? 'theme-picked' : ''}>
            <input type="radio" name="console-theme" value={key} checked={choice === key}
              disabled={busy} onChange={() => select(key)} />
            <span className="theme-chip" style={{ backgroundColor: colors[key][0] }} aria-hidden="true">
              {choice === key && <svg viewBox="0 0 20 20" width="18" height="18"><path d="M4 10l4 4 8-8" fill="none" stroke="white" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"/></svg>}
            </span>
            {names[key]}
          </label>)}
      </div>
      <label className={custom ? 'theme-custom theme-picked' : 'theme-custom'}>
        <input type="color" aria-label="自定义颜色" value={swatch} disabled={busy}
          onChange={event => select(event.currentTarget.value as Theme)} />
        <span>自定义颜色</span>
        <span className="theme-hex">{swatch.toUpperCase()}</span>
        {custom && <span className="theme-active">已选</span>}
      </label>
      {custom && paletteFor(current)[0] !== swatch.toLowerCase() &&
        <p className="theme-contrast" role="status">为保证白字清晰，按钮底色已自动加深。</p>}
      {failed && <Alert type="warning" title="主题色读取失败" action={<Button onClick={reload}>重试</Button>} />}
      {error && <Alert type="error" title={error} />}
    </Modal>
  </>;
}
