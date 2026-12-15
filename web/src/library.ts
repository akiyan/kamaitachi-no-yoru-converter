import {filename, formats, machines, type Job, type Target} from './jobs';
import './library.css';

const descriptions = {md: 'メガドライブ', gg: 'ゲームギア', msx: 'MSX-MUSIC'};

function choiceIcon(value: Target | Job['kind']) {
  const input = document.querySelector(`#settings input[value="${value}"]`)!;
  return input.closest('label')!.querySelector('svg')!.cloneNode(true);
}

function actionIcon(path: string) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  const shape = document.createElementNS(svg.namespaceURI, 'path');
  shape.setAttribute('d', path);
  svg.append(shape);
  return svg;
}

function machineGroup(target: Target) {
  const section = document.createElement('section');
  section.className = 'group';
  const heading = document.createElement('h2');
  const description = document.createElement('small');
  description.textContent = descriptions[target];
  heading.append(choiceIcon(target), machines[target], description);
  if (target === 'msx') {
    const note = document.createElement('span');
    note.className = 'bios';
    note.textContent = 'BIOSが必要なため保存のみ';
    heading.append(note);
  }
  section.append(heading);
  return section;
}

export function renderLibrary(
  queue: Job[], outputs: Map<string, Blob>, current: number, suspended: string | undefined,
  onPlay: (job: Job) => void,
): void {
  const results = document.getElementById('results')!;
  for (const link of results.querySelectorAll<HTMLAnchorElement>('a.save')) URL.revokeObjectURL(link.href);
  results.replaceChildren();

  const groups = new Map<Target, HTMLElement>();
  for (const [index, job] of queue.entries()) {
    const {target, kind} = job;
    let group = groups.get(target);
    if (!group) {
      group = machineGroup(target);
      groups.set(target, group);
      results.append(group);
    }

    const row = document.createElement('div');
    row.className = 'entry';
    const item = document.createElement('div');
    item.className = 'item';
    const title = document.createElement('b');
    title.textContent = `${formats[kind]}ROM`;
    item.append(title);
    row.append(choiceIcon(kind), item);
    group.append(row);

    const name = filename(job);
    const blob = outputs.get(name);
    if (!blob) {
      const status = document.createElement('span');
      status.className = 'pending';
      if (index === current) {
        status.classList.add('busy');
        status.textContent = '変換中…';
      } else {
        status.textContent = current >= 0 && index > current ? '待機中' : '未完了';
      }
      row.append(status);
      continue;
    }

    const info = document.createElement('small');
    const separator = document.createElement('i');
    separator.textContent = '/';
    info.append(name.slice(name.lastIndexOf('.')), separator, `${blob.size / 131072} Mbit`);
    item.append(info);

    const label = `${machines[target]} ${title.textContent}`;
    if (target !== 'msx') {
      const launch = document.createElement('button');
      const action = suspended === name ? '再開' : '起動';
      launch.type = 'button';
      launch.className = 'launch';
      launch.dataset.filename = name;
      launch.setAttribute('aria-label', `${label}を${action}`);
      launch.disabled = current >= 0;
      launch.append(actionIcon('M5 3L21 12 5 21Z'), action);
      launch.onclick = () => onPlay(job);
      row.append(launch);
    }

    const save = document.createElement('a');
    save.className = 'save';
    save.download = save.title = name;
    save.href = URL.createObjectURL(blob);
    save.setAttribute('aria-label', `${label}を保存`);
    save.append(actionIcon('M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5'), '保存');
    row.append(save);
  }
}
