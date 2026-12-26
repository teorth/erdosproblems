const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

function app(search = '') {
    const input = { value: '100' };
    const document = {
        readyState: 'loading',
        addEventListener() {},
        getElementById(id) { return id === 'page-size' ? input : null; }
    };
    const context = vm.createContext({ URLSearchParams, window: { location: { search } }, document, console });
    for (const file of ['utils.js', 'url-state.js', 'app.js']) {
        vm.runInContext(fs.readFileSync(path.join(__dirname, '../docs', file), 'utf8'), context);
    }
    return { context, input };
}

test('search matches proof sources and notes on split status records', () => {
    const { context } = app();
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../docs/filters.js'), 'utf8'), context);
    const row = {
        number: '42',
        informal_status: { state: 'proved', note: 'Uses a sieve estimate' },
        formal_status: { state: 'Lean', url: 'https://github.com/Owner/Proof/blob/abc123/Main.lean' }
    };
    const rows = [{ number: '1' }, row];
    for (const term of ['owner/proof', 'ABC123', 'sieve estimate']) {
        assert.deepEqual(context.searchProblems(rows, term), [row]);
    }
});

test('invalid sort settings fall back to a supported column and direction', () => {
    for (const column of ['"', 'missing', 'number"][' ]) {
        const { context } = app('?sort=' + encodeURIComponent(column) + '&dir=sideways');
        const state = context.loadStateFromURL();
        assert.equal(state.sortColumn, 'number');
        assert.equal(state.sortDirection, 'asc');
    }
});

test('valid sorting and legacy combined status links retain their meaning', () => {
    const { context } = app('?sort=prize&dir=desc&status=proved%20(Lean)&page=2&pageSize=50');
    const state = context.loadStateFromURL();
    assert.equal(state.sortColumn, 'prize');
    assert.equal(state.sortDirection, 'desc');
    assert.equal(state.statusFilter, 'proved');
    assert.equal(state.formalFilter, 'Lean');
    assert.equal(state.page, 2);
    assert.equal(state.pageSize, 50);
});

for (const value of ['0', '-1', '1.5', '1e3', '9007199254740993', '9'.repeat(400)]) {
    test('URL pagination rejects invalid or unsafe integers: ' + value.slice(0, 20), () => {
        const { context } = app('?page=' + value + '&pageSize=' + value);
        const state = context.loadStateFromURL();
        assert.equal(state.page, 1);
        assert.equal(state.pageSize, 100);
    });
    test('page size input keeps the last valid value: ' + value.slice(0, 20), () => {
        const { context, input } = app();
        input.value = value;
        assert.equal(context.getPageSizeFromUI(), 100);
    });
}

test('large safe page sizes remain supported', () => {
    const { context, input } = app('?pageSize=10000');
    assert.equal(context.loadStateFromURL().pageSize, 10000);
    input.value = '10000';
    assert.equal(context.getPageSizeFromUI(), 10000);
});

test('committing a bad or unchanged page size leaves the current page alone', () => {
    const { context, input } = app();
    const handlers = {};
    input.addEventListener = (event, handler) => { handlers[event] = handler; };
    context.clearTimeout = () => {};
    let updates = 0;
    context.updateTable = () => { updates++; };
    vm.runInContext('currentPage = 4', context);
    context.initializePaginationListeners();

    for (const value of ['', '0', '2.5', '100']) {
        input.value = value;
        handlers.change();
        assert.equal(vm.runInContext('currentPage', context), 4);
        assert.equal(input.value, '100');
        assert.equal(updates, 0);
    }
    input.value = '50';
    handlers.change();
    assert.equal(vm.runInContext('currentPage', context), 1);
    assert.equal(vm.runInContext('pageSize', context), 50);
    assert.equal(updates, 1);
});
