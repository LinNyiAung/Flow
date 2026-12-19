import { useCallback, useEffect, useState } from 'react';
import { ArrowDown, ArrowUp, Coins, Pencil, Plus } from 'lucide-react';
import { canWrite, getAdminCurrencies, reorderCurrencies, updateCurrency } from './api';
import { useConfirm, useNotify } from './ui';
import { actionErrorMessage, refusalText } from './refusals';
import CurrencyDialog from './CurrencyDialog';
import { currencyErrorText, moveCode } from './currenciesShared';
import {
  Badge, Button, Card, DataTable, EmptyState, ErrorState, IconButton, NoteBar, PageHeader, ReloadButton, Skeleton, Switch, cx,
} from './kit';

const arrowBtn = 'h-6 w-6 inline-flex items-center justify-center rounded-full border-0 bg-transparent text-muted cursor-pointer hover:bg-hover hover:text-ink disabled:opacity-30 disabled:cursor-not-allowed disabled:hover:bg-transparent flex-shrink-0 focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade';

const SWITCH_NOTE = 'Switching a currency off keeps everything already in it working; people just can\'t pick it for anything new. The server uses a change within a minute; phones get it the next time the app is opened.';

// The two arrows that move a currency one place. Only for people who can edit.
function OrderArrows({ item, index, last, busy, onMove }) {
  return (
    <div className="flex flex-col items-center">
      <button type="button" onClick={() => onMove(item, -1)} disabled={busy || index === 0} aria-label={`Move ${item.name} up`} title="Move up" className={arrowBtn}>
        <ArrowUp size={14} aria-hidden="true" />
      </button>
      <button type="button" onClick={() => onMove(item, 1)} disabled={busy || last} aria-label={`Move ${item.name} down`} title="Move down" className={arrowBtn}>
        <ArrowDown size={14} aria-hidden="true" />
      </button>
    </div>
  );
}

function Words({ aliases }) {
  if (!aliases || aliases.length === 0) return <span className="text-muted">None</span>;
  return (
    <div className="flex flex-wrap gap-1.5">
      {aliases.map((w) => <Badge key={w} tone="grey">{w}</Badge>)}
    </div>
  );
}

function NameCell({ item }) {
  return (
    <div className="flex flex-col gap-px min-w-0">
      <span className="font-bold text-ink break-words">{item.name}</span>
      {item.name_my && <span lang="my" className="text-xs text-muted break-words">{item.name_my}</span>}
    </div>
  );
}

function OnControl({ item, writable, busy, onToggle }) {
  if (!writable) return <Badge tone={item.active ? 'jade' : 'grey'}>{item.active ? 'On' : 'Off'}</Badge>;
  const locked = item.active && item.signup_default;
  return (
    <Switch checked={item.active} onChange={() => onToggle(item)} label={`${item.name} is ${item.active ? 'on' : 'off'}`}
      disabled={busy || locked} title={locked ? refusalText('signup_currency') : undefined} />
  );
}

function SignupBadge({ item }) {
  return item.signup_default ? <Badge tone="blue">Starts new accounts</Badge> : null;
}

/**
 * App > Currencies. The currency list people pick from, with their signs, names and the words voice entry and Ko Toe
 * Pwar understand. Admins add, edit, switch on or off and reorder (with arrows); moderators only read. The code and
 * decimals are fixed once a currency is added. Every write goes through one `busy` flag so a double click can't send twice.
 */
const Currencies = ({ token, adminRole }) => {
  const writable = canWrite(adminRole);
  const notify = useNotify();
  const askConfirm = useConfirm();
  const [refreshKey, setRefreshKey] = useState(0);
  const [data, setData] = useState({ key: null, items: null, error: null });
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState(null); // null | { currency: null } (add) | { currency } (edit)

  const loading = data.key !== refreshKey;
  const reload = useCallback(() => setRefreshKey((k) => k + 1), []);

  useEffect(() => {
    let cancelled = false;
    getAdminCurrencies(token)
      .then((r) => { if (!cancelled) setData({ key: refreshKey, items: Array.isArray(r?.items) ? r.items : [], error: null }); })
      .catch((err) => {
        if (cancelled) return;
        // A failed reload keeps the rows already on screen.
        setData((d) => ({ key: refreshKey, items: d.items, error: actionErrorMessage(err, 'Failed to load currencies') }));
      });
    return () => { cancelled = true; };
  }, [token, refreshKey]);

  const items = data.items;
  const failed = data.error && !loading;

  const move = async (item, delta) => {
    if (busy || !items) return;
    const codes = items.map((c) => c.code);
    const next = moveCode(codes, item.code, delta);
    if (next.every((c, i) => c === codes[i])) return;
    setBusy(true);
    try {
      const r = await reorderCurrencies(token, next);
      if (Array.isArray(r?.items)) setData((d) => ({ ...d, items: r.items }));
      notify('success', 'Order saved.');
    } catch (err) {
      notify('error', currencyErrorText(err, 'Could not save the order', actionErrorMessage));
      reload();
    } finally {
      setBusy(false);
    }
  };

  const setActive = async (item, active) => {
    setBusy(true);
    try {
      await updateCurrency(token, item.code, { active });
      notify('success', `${item.name} is ${active ? 'on' : 'off'}.`);
      reload();
    } catch (err) {
      notify('error', currencyErrorText(err, 'Could not change the currency', actionErrorMessage));
      reload();
    } finally {
      setBusy(false);
    }
  };

  const toggle = async (item) => {
    if (busy) return;
    if (item.active) {
      await askConfirm({
        title: `Switch off ${item.name}?`,
        message: 'Everything already in it keeps working; people can\'t pick it for anything new.',
        confirmLabel: 'Switch off',
        tone: 'danger',
        errorText: 'Could not switch the currency off',
        run: async () => {
          try {
            await updateCurrency(token, item.code, { active: false });
          } catch (err) {
            reload();
            throw new Error(currencyErrorText(err, 'Could not switch the currency off', actionErrorMessage));
          }
        },
      }).then((done) => {
        if (done) { notify('success', `${item.name} is off.`); reload(); }
      });
      return;
    }
    await setActive(item, true);
  };

  const editButton = (item) => (
    <IconButton label={`Edit ${item.name}`} icon={Pencil} size="sm" onClick={() => setDialog({ currency: item })} disabled={busy} />
  );

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="App"
        title="Currencies"
        description="The currencies people can use, their signs and names, and the words voice entry and Ko Toe Pwar understand for each."
        actions={(
          <>
            <ReloadButton onClick={reload} loading={loading} />
            {writable && <Button variant="primary" icon={Plus} onClick={() => setDialog({ currency: null })} disabled={busy}>Add currency</Button>}
          </>
        )}
      />

      {failed && <ErrorState title={data.error} onRetry={reload} />}

      {!(failed && !items) && (
        <Card title="Currencies" subtitle={`In this order in every currency picker.${writable ? ' Use the arrows to reorder.' : ''}`} padded={false}>
          {!items ? (
            <div aria-busy="true" aria-label="Loading currencies" className="flex flex-col gap-3 p-5 border-t border-line">
              <Skeleton className="h-4 w-1/3" />
              <Skeleton className="h-4 w-2/3" />
              <Skeleton className="h-4 w-1/2" />
            </div>
          ) : items.length === 0 ? (
            <div className="p-4 pt-0"><EmptyState icon={Coins} title="No currencies yet." /></div>
          ) : (
            <>
              <div className="hidden md:block border-t border-line">
                <DataTable minWidth={820} aria-label="Currencies">
                  <thead>
                    <tr>
                      {writable && <th scope="col">Order</th>}
                      <th scope="col">Code</th>
                      <th scope="col">Sign</th>
                      <th scope="col">Name</th>
                      <th scope="col">Decimals</th>
                      <th scope="col">Words</th>
                      <th scope="col">On</th>
                      {writable && <th scope="col" className="!text-right"><span className="sr-only">Edit</span></th>}
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((item, i) => (
                      <tr key={item.code} className={cx(!item.active && 'opacity-70')}>
                        {writable && <td><OrderArrows item={item} index={i} last={i === items.length - 1} busy={busy} onMove={move} /></td>}
                        <td>
                          <div className="flex flex-col gap-1 items-start">
                            <span className="font-extrabold text-ink">{item.code.toUpperCase()}</span>
                            <SignupBadge item={item} />
                          </div>
                        </td>
                        <td className="font-bold text-ink">{item.symbol}</td>
                        <td><NameCell item={item} /></td>
                        <td>{item.decimals}</td>
                        <td className="max-w-[260px]"><Words aliases={item.aliases} /></td>
                        <td><OnControl item={item} writable={writable} busy={busy} onToggle={toggle} /></td>
                        {writable && <td><div className="flex justify-end">{editButton(item)}</div></td>}
                      </tr>
                    ))}
                  </tbody>
                </DataTable>
              </div>

              {/* Phones: one card per currency (PhoneCurrencies). */}
              <ul className="md:hidden list-none m-0 p-3 flex flex-col gap-2.5 border-t border-line">
                {items.map((item, i) => (
                  <li key={item.code} className={cx('flex gap-3 p-3.5 rounded-[14px] bg-card border border-line min-w-0', !item.active && 'opacity-70')}>
                    {writable && <OrderArrows item={item} index={i} last={i === items.length - 1} busy={busy} onMove={move} />}
                    <div className="flex-1 min-w-0 flex flex-col gap-2.5">
                      <div className="flex items-start justify-between gap-2.5 min-w-0">
                        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 min-w-0">
                          <span className="font-extrabold text-ink">{item.code.toUpperCase()}</span>
                          <span className="font-bold text-ink">{item.symbol}</span>
                          <span className="text-xs text-muted">{item.decimals} {item.decimals === 1 ? 'decimal' : 'decimals'}</span>
                          <SignupBadge item={item} />
                        </div>
                        <OnControl item={item} writable={writable} busy={busy} onToggle={toggle} />
                      </div>
                      <NameCell item={item} />
                      <Words aliases={item.aliases} />
                      {writable && (
                        <div>
                          <Button size="sm" icon={Pencil} aria-label={`Edit ${item.name}`} onClick={() => setDialog({ currency: item })} disabled={busy}>Edit</Button>
                        </div>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </>
          )}
        </Card>
      )}

      <NoteBar>{SWITCH_NOTE}</NoteBar>

      {dialog && writable && (
        <CurrencyDialog key={dialog.currency?.code ?? 'new'} token={token} currency={dialog.currency}
          onClose={() => setDialog(null)} onSaved={reload} />
      )}
    </div>
  );
};

export default Currencies;
