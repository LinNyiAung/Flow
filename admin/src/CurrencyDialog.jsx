import { useMemo, useState } from 'react';
import { Coins } from 'lucide-react';
import { addCurrency, updateCurrency } from './api';
import { Badge, Button, Modal, TextArea, TextField } from './kit';
import { actionErrorMessage } from './refusals';
import { useNotify } from './ui';
import { useDiscardClose } from './useDiscardClose';
import { aliasesText, checkCurrency, currencyChanges, currencyErrorText, currencyGone, parseAliases } from './currenciesShared';

/**
 * Add a currency (`currency` is null) or edit one. The code and the decimals are chosen when adding and can't be
 * changed afterwards, so an edit doesn't show them as fields. `onSaved()` runs after a save (the page re-reads the
 * list); a currency that no longer exists closes the pop-up and calls `onSaved` too so the page shows the truth.
 */
const CurrencyDialog = ({ token, currency, onClose, onSaved }) => {
  const notify = useNotify();
  const isNew = !currency;
  const [code, setCode] = useState('');
  const [decimals, setDecimals] = useState('2');
  const [symbol, setSymbol] = useState(currency?.symbol ?? '');
  const [name, setName] = useState(currency?.name ?? '');
  const [nameMy, setNameMy] = useState(currency?.name_my ?? '');
  const [wordsText, setWordsText] = useState(aliasesText(currency?.aliases));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [tried, setTried] = useState(false);

  const aliases = useMemo(() => parseAliases(wordsText), [wordsText]);
  const draft = { code, decimals, symbol, name, name_my: nameMy, aliases };
  const problems = checkCurrency(draft, { isNew });
  const changes = isNew ? null : currencyChanges(currency, draft);
  const dirty = isNew
    ? code.trim() !== '' || symbol.trim() !== '' || name.trim() !== '' || nameMy.trim() !== '' || aliases.length > 0 || decimals !== '2'
    : Object.keys(changes).length > 0;
  const requestClose = useDiscardClose(dirty, onClose, 'You have typed changes and nothing is saved yet.');
  const nothingToSave = !isNew && Object.keys(changes).length === 0;
  const shown = (field) => (tried ? problems[field] : undefined);

  const submit = async () => {
    if (busy) return;
    setTried(true);
    if (Object.keys(problems).length > 0 || nothingToSave) return;
    setBusy(true);
    setError('');
    try {
      if (isNew) {
        const body = {
          code: code.trim().toLowerCase(), symbol: symbol.trim(), name: name.trim(), decimals: Number(decimals), aliases, active: true,
        };
        if (nameMy.trim()) body.name_my = nameMy.trim();
        await addCurrency(token, body);
        notify('success', `${body.code.toUpperCase()} added.`);
      } else {
        await updateCurrency(token, currency.code, changes);
        notify('success', `${currency.code.toUpperCase()} saved.`);
      }
      onClose();
      onSaved();
    } catch (err) {
      const message = currencyErrorText(err, isNew ? 'Failed to add the currency' : 'Failed to save the currency', actionErrorMessage);
      if (currencyGone(err)) {
        onClose();
        notify('error', message);
        onSaved();
        return;
      }
      setError(message);
      setBusy(false);
    }
  };

  const title = isNew ? 'Add currency' : `Edit ${currency.code.toUpperCase()}`;
  return (
    <Modal
      title={title}
      size="md"
      onClose={busy ? () => {} : requestClose}
      closeOnBackdrop={false}
      footer={(
        <>
          <Button onClick={requestClose} disabled={busy}>Cancel</Button>
          <Button variant="primary" icon={Coins} onClick={submit} busy={busy} disabled={nothingToSave}>
            {isNew ? 'Add currency' : 'Save'}
          </Button>
        </>
      )}
    >
      <form onSubmit={(e) => { e.preventDefault(); submit(); }} className="flex flex-col gap-4">
        {isNew && (
          <div className="grid grid-cols-1 min-[420px]:grid-cols-2 gap-3">
            <TextField label="Code" value={code} onChange={(e) => setCode(e.target.value)} maxLength={3} autoFocus autoComplete="off"
              hint="Three letters, like THB. It can't be changed later." error={shown('code')} disabled={busy} />
            <TextField label="Decimals" inputMode="numeric" value={decimals} onChange={(e) => setDecimals(e.target.value.replace(/\D/g, '').slice(0, 1))}
              hint="Decimals can't be changed later: amounts already kept in it would change." error={shown('decimals')} disabled={busy} />
          </div>
        )}
        <div className="grid grid-cols-1 min-[420px]:grid-cols-[110px_1fr] gap-3">
          <TextField label="Sign" value={symbol} onChange={(e) => setSymbol(e.target.value)} maxLength={5} autoComplete="off"
            error={shown('symbol')} disabled={busy} autoFocus={!isNew} />
          <TextField label="Name" value={name} onChange={(e) => setName(e.target.value)} maxLength={40} autoComplete="off"
            error={shown('name')} disabled={busy} />
        </div>
        <TextField label="Myanmar name (optional)" lang="my" value={nameMy} onChange={(e) => setNameMy(e.target.value)} maxLength={40}
          autoComplete="off" error={shown('name_my')} disabled={busy} />
        <div className="flex flex-col gap-2">
          <TextArea label="Words voice entry understands" rows={3} value={wordsText} onChange={(e) => setWordsText(e.target.value)}
            hint="One per line or separated by commas, like ks or kyat. One word can only mean one currency."
            error={shown('aliases')} disabled={busy} />
          {aliases.length > 0 && (
            <div className="flex flex-wrap gap-1.5" aria-label="Words as they will be saved">
              {aliases.map((w) => <Badge key={w} tone="grey">{w}</Badge>)}
            </div>
          )}
        </div>
        {isNew && (
          <p className="m-0 text-[13px] text-muted leading-normal">
            Numbers &amp; times has no amounts for a new currency until you set them.
          </p>
        )}
        {error && <div role="alert" className="text-xs text-red break-words">{error}</div>}
        <button type="submit" className="hidden" tabIndex={-1} aria-hidden="true" />
      </form>
    </Modal>
  );
};

export default CurrencyDialog;
