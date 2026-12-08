const byId = (id) => document.getElementById(id);
const filters = byId('filters');
const number = new Intl.NumberFormat('zh-CN');
const postHeaders = {'X-NSFC-Local': '1'};
let current = new URLSearchParams();
let activeSearch;
let page = 1;

function node(tag, value, className) {
  const result = document.createElement(tag);
  if (value !== undefined) result.textContent = value;
  if (className) result.className = className;
  return result;
}

function status(id, value, error = false) {
  const el = byId(id);
  el.textContent = value;
  el.classList.toggle('error', error);
}

async function request(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}

function siteLink(text, raw, renderText = false) {
  try {
    const url = new URL(raw);
    if (['http:', 'https:'].includes(url.protocol)) {
      const link = node('a', text);
      link.href = url.href;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      return link;
    }
  } catch { /* Missing or malformed source link. */ }
  return renderText ? node('span', text) : null;
}

function showSources(sources) {
  const select = byId('search-source');
  const selected = select.value;
  select.replaceChildren(new Option('全部来源', ''), ...sources.map((item) => new Option(item.label, item.id)));
  if ([...select.options].some((option) => option.value === selected)) select.value = selected;
  const items = sources.map((source) => {
    const li = node('li');
    const years = source.first_year ? `批准年 ${source.first_year}–${source.last_year}` : '缺批准年度';
    const start = source.first_start ? ` · 开始年份 ${source.first_start}–${source.last_start}` : '';
    li.append(siteLink(source.label, source.url, true), node('span', ` · ${number.format(source.accepted)} 个项目 · ${years}${start} · ${number.format(source.known_codes)} 项有申请代码`, 'hint'));
    return li;
  });
  byId('sources').replaceChildren(...items);
}

function showTeams({teams}) {
  const select = byId('search-team');
  const selected = select.value;
  select.replaceChildren(new Option('全部项目', ''), ...teams.map((team) => new Option(team, team)));
  if (teams.includes(selected)) select.value = selected;
}

function facet(title, values) {
  const block = node('section', undefined, 'panel facet');
  block.append(node('h3', title));
  if (!values.length) {
    block.append(node('p', '该字段暂无数据', 'hint'));
    return block;
  }
  const max = Math.max(...values.map((row) => row.n));
  const list = node('ul');
  for (const row of values) {
    const entry = node('li');
    const label = node('span', row.item);
    label.title = row.item;
    const bar = node('meter');
    bar.max = max;
    bar.value = row.n;
    bar.setAttribute('aria-label', `${row.item}项目数`);
    entry.append(label, bar, node('span', number.format(row.n)));
    list.append(entry);
  }
  block.append(list);
  return block;
}

function showResult(data) {
  const {summary, groups, records, year_basis, limit} = data;
  const yearLabel = year_basis === 'approval' ? '批准年度' : '开始年份';
  const boxes = [
    ['匹配项目', number.format(summary.total)],
    [`有${yearLabel}`, number.format(summary.known_years)],
    ['已公开经费（万元）', summary.known_funding ? number.format(summary.known_funding_wan) : '—'],
  ];
  byId('metrics').replaceChildren(...boxes.map(([label, value]) => {
    const box = node('div', undefined, 'metric');
    box.append(node('span', label), node('strong', value));
    return box;
  }));
  byId('coverage').textContent = `${number.format(summary.known_codes)} 项有申请代码 · ${number.format(summary.known_funding)} 项有经费字段`;
  byId('facets').replaceChildren(facet(`最近 8 个有记录的${yearLabel}`, groups.years.slice(-8)),
    facet('依托单位项目数前 8', groups.institutions.slice(0, 8)), facet('资助类别项目数前 8', groups.types.slice(0, 8)),
    facet('负责人 × 依托单位', groups.people.slice(0, 8).map((row) => ({...row, item: [row.item, row.institution].filter(Boolean).join(' · ')}))));
  byId('display-year').textContent = yearLabel;
  byId('records').replaceChildren(...records.map((record) => {
    const row = node('tr');
    const title = node('td');
    const details = node('details');
    details.append(node('summary', record.title), node('p', `批准号 ${record.approval_no}`));
    if (record.keywords) details.append(node('p', `关键词 ${record.keywords}`));
    if (record.abstract) details.append(node('p', record.abstract));
    if (record.team_evidence) details.append(node('p', record.team_evidence));
    const original = siteLink('原始项目页', record.url);
    if (original) details.append(original);
    title.append(details, node('p', record.approval_no, 'hint'));
    if (record.team_status) title.append(node('p', record.team_status === 'confirmed' ? '课题组归属已确认' : '课题组候选', 'hint'));
    row.append(title, node('td', record.pi || '—'), node('td', record.institution || '—'),
      node('td', record[year_basis === 'approval' ? 'year' : 'start_year'] ?? '—'),
      node('td', [record.project_type, record.code].filter(Boolean).join(' / ') || '—'),
      node('td', record.funding_wan === null ? '—' : number.format(record.funding_wan)),
      node('td', record.source));
    return row;
  }));
  if (!records.length) {
    const message = node('td', '当前条件下无记录。');
    message.colSpan = 7;
    const row = node('tr');
    row.append(message);
    byId('records').append(row);
  }
  byId('range').textContent = records.length ? `${(page - 1) * limit + 1}–${(page - 1) * limit + records.length} / ${number.format(summary.total)}` : '';
  byId('previous').disabled = page <= 1;
  byId('next').disabled = page * limit >= summary.total;
}

function showPeople(data) {
  const target = byId('people');
  target.hidden = !data.candidates.length;
  const heading = node('h3', `${data.name} · 依托单位候选`);
  const explanation = node('p', '按单位核对同名记录。跨单位和同单位的身份仍需结合公开履历确认。', 'hint');
  const line = node('p');
  for (const row of data.candidates) {
    if (line.childNodes.length) line.append(' · ');
    if (row.institution) {
      const button = node('button', `${row.institution} ${row.n} 项`, 'quiet');
      button.type = 'button';
      button.addEventListener('click', () => {
        filters.elements.institution.value = row.institution;
        beginSearch();
      });
      line.append(button);
    } else {
      line.append(`单位缺失 ${row.n} 项`);
    }
  }
  target.replaceChildren(heading, explanation, line);
}

async function runSearch() {
  activeSearch?.abort();
  activeSearch = new AbortController();
  const opts = {signal: activeSearch.signal};
  const params = new URLSearchParams(current);
  params.set('page', page);
  byId('people').hidden = true;
  status('search-hint', '查询中…');
  try {
    const data = await request(`/api/projects?${params}`, opts);
    showResult(data);
    byId('export').href = `/api/export.csv?${current}`;
    status('search-hint', data.summary.total ? '' : '当前条件无记录。请核对数据来源和年份口径。');
    if (params.get('pi')) {
      params.delete('institution');
      showPeople(await request(`/api/people?${params}`, opts));
    }
  } catch (error) {
    if (error.name !== 'AbortError') status('search-hint', error.message, true);
  }
}

function beginSearch() {
  current = new URLSearchParams(new FormData(filters));
  page = 1;
  return runSearch();
}

filters.addEventListener('submit', (event) => { event.preventDefault(); beginSearch(); });
filters.addEventListener('reset', () => { setTimeout(beginSearch, 0); });
byId('previous').addEventListener('click', () => { page -= 1; runSearch(); });
byId('next').addEventListener('click', () => { page += 1; runSearch(); });
byId('example').addEventListener('click', () => {
  filters.reset();
  filters.elements.q.value = '非线性';
  filters.elements.institution.value = '吉林大学';
  filters.elements.year_basis.value = 'start';
});

byId('import-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = event.target;
  const button = form.querySelector('button');
  button.disabled = true;
  status('import-message', '导入中…');
  try {
    const data = await request('/api/import', {method: 'POST', headers: postHeaders, body: new FormData(form)});
    status('import-message', `${data.reused ? '已存在' : '已导入'} ${data.accepted} 项，跳过 ${data.rejected} 条无效记录，合并 ${data.duplicates} 条重复记录。`);
    showSources(await request('/api/sources'));
    await beginSearch();
  } catch (error) {
    status('import-message', error.message, true);
  } finally {
    button.disabled = false;
  }
});

const teamForm = byId('team-form');
teamForm.elements.action.addEventListener('change', () => {
  const group = teamForm.elements.action.value === 'member' ? 'member' : 'decision';
  for (const label of teamForm.querySelectorAll('[data-fields]')) {
    label.hidden = label.dataset.fields !== group;
    label.querySelector('input').required = !label.hidden;
  }
});
teamForm.elements.action.dispatchEvent(new Event('change'));
teamForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  const body = Object.fromEntries(new FormData(teamForm));
  try {
    showTeams(await request('/api/teams', {method: 'POST', headers: {...postHeaders, 'Content-Type': 'application/json'}, body: JSON.stringify(body)}));
    status('team-message', '已保存核对记录。');
    byId('search-team').value = body.team.trim();
    await beginSearch();
  } catch (error) {
    status('team-message', error.message, true);
  }
});

Promise.all([request('/api/sources'), request('/api/teams')])
  .then(([sources, teams]) => {
    showSources(sources);
    showTeams(teams);
    if (sources.every((source) => !source.known_years) && sources.some((source) => source.first_start)) {
      filters.elements.year_basis.value = 'start';
    }
    return beginSearch();
  })
  .catch((error) => status('search-hint', error.message, true));
