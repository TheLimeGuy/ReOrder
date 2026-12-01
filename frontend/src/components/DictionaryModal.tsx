import { useEffect, useState } from "react";
import {
  Badge,
  Button,
  Label,
  Modal,
  Tabs,
  TextInput,
} from "flowbite-react";
import { DictionaryConfig } from "../types/stock";

interface DictionaryModalProps {
  open: boolean;
  onClose: () => void;
  dictionary: DictionaryConfig | null;
  onSave: (updated: DictionaryConfig) => Promise<void>;
}

export function DictionaryModal({
  open,
  onClose,
  dictionary,
  onSave,
}: DictionaryModalProps) {
  const [draft, setDraft] = useState<DictionaryConfig | null>(dictionary);
  const [saving, setSaving] = useState(false);

  const [synKey, setSynKey] = useState("");
  const [synVal, setSynVal] = useState("");
  const [phraseKey, setPhraseKey] = useState("");
  const [phraseVal, setPhraseVal] = useState("");
  const [ignoredWord, setIgnoredWord] = useState("");

  useEffect(() => {
    if (open && dictionary) {
      setDraft(JSON.parse(JSON.stringify(dictionary)) as DictionaryConfig);
    }
  }, [open, dictionary]);

  if (!draft) return null;

  const handleSave = async () => {
    setSaving(true);
    try {
      await onSave(draft);
      onClose();
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal show={open} onClose={onClose} size="3xl">
      <Modal.Header>Description Dictionary & Grouping Rules</Modal.Header>
      <Modal.Body className="max-h-[70vh] overflow-y-auto">
        <Tabs variant="underline">
          <Tabs.Item active title="Synonyms & Typos">
            <div className="space-y-4">
              <div className="flex flex-wrap items-end gap-2">
                <div className="flex-1 min-w-[140px]">
                  <Label value="Short / Typo" className="mb-1 block text-xs" />
                  <TextInput
                    sizing="sm"
                    placeholder="e.g. bk or logitec"
                    value={synKey}
                    onChange={(e) => setSynKey(e.target.value)}
                  />
                </div>
                <div className="flex-1 min-w-[140px]">
                  <Label value="Canonical Word" className="mb-1 block text-xs" />
                  <TextInput
                    sizing="sm"
                    placeholder="e.g. black or logitech"
                    value={synVal}
                    onChange={(e) => setSynVal(e.target.value)}
                  />
                </div>
                <Button
                  size="sm"
                  color="blue"
                  onClick={() => {
                    const k = synKey.trim().toLowerCase();
                    const v = synVal.trim().toLowerCase();
                    if (!k || !v) return;
                    setDraft({
                      ...draft,
                      synonyms: { ...draft.synonyms, [k]: v },
                    });
                    setSynKey("");
                    setSynVal("");
                  }}
                >
                  Add
                </Button>
              </div>

              <div className="flex flex-wrap gap-2">
                {Object.entries(draft.synonyms).map(([k, v]) => (
                  <Badge key={k} color="info" className="flex items-center gap-1.5 py-1 px-2">
                    <span>
                      {k} → {v}
                    </span>
                    <button
                      type="button"
                      className="ml-1 font-bold text-red-600 hover:text-red-800 dark:text-red-400 dark:hover:text-red-300"
                      onClick={() => {
                        const next = { ...draft.synonyms };
                        delete next[k];
                        setDraft({ ...draft, synonyms: next });
                      }}
                    >
                      ×
                    </button>
                  </Badge>
                ))}
                {Object.entries(draft.typos).map(([k, v]) => (
                  <Badge key={`typo-${k}`} color="purple" className="flex items-center gap-1.5 py-1 px-2">
                    <span>
                      typo: {k} → {v}
                    </span>
                    <button
                      type="button"
                      className="ml-1 font-bold text-red-600 hover:text-red-800 dark:text-red-400 dark:hover:text-red-300"
                      onClick={() => {
                        const next = { ...draft.typos };
                        delete next[k];
                        setDraft({ ...draft, typos: next });
                      }}
                    >
                      ×
                    </button>
                  </Badge>
                ))}
              </div>
            </div>
          </Tabs.Item>

          <Tabs.Item title="Phrases & Ignored Words">
            <div className="space-y-5">
              <div>
                <h4 className="mb-2 text-sm font-semibold text-gray-800 dark:text-neutral-200">
                  Phrase Replacements
                </h4>
                <div className="mb-2 flex flex-wrap items-end gap-2">
                  <TextInput
                    sizing="sm"
                    placeholder="Phrase (e.g. type c)"
                    value={phraseKey}
                    onChange={(e) => setPhraseKey(e.target.value)}
                  />
                  <TextInput
                    sizing="sm"
                    placeholder="Replacement (e.g. usb-c)"
                    value={phraseVal}
                    onChange={(e) => setPhraseVal(e.target.value)}
                  />
                  <Button
                    size="sm"
                    color="blue"
                    onClick={() => {
                      const k = phraseKey.trim().toLowerCase();
                      const v = phraseVal.trim().toLowerCase();
                      if (!k || !v) return;
                      setDraft({
                        ...draft,
                        phraseReplacements: {
                          ...draft.phraseReplacements,
                          [k]: v,
                        },
                      });
                      setPhraseKey("");
                      setPhraseVal("");
                    }}
                  >
                    Add
                  </Button>
                </div>
                <div className="flex flex-wrap gap-2">
                  {Object.entries(draft.phraseReplacements).map(([k, v]) => (
                    <Badge key={k} color="gray" className="flex items-center gap-1.5">
                      <span>
                        "{k}" → {v}
                      </span>
                      <button
                        type="button"
                        className="ml-1 font-bold text-red-600 hover:text-red-800 dark:text-red-400 dark:hover:text-red-300"
                        onClick={() => {
                          const next = { ...draft.phraseReplacements };
                          delete next[k];
                          setDraft({ ...draft, phraseReplacements: next });
                        }}
                      >
                        ×
                      </button>
                    </Badge>
                  ))}
                </div>
              </div>

              <div>
                <h4 className="mb-2 text-sm font-semibold text-gray-800 dark:text-neutral-200">
                  Ignored When Grouping (Colors, etc.)
                </h4>
                <div className="mb-2 flex gap-2">
                  <TextInput
                    sizing="sm"
                    placeholder="Add word (e.g. bronze)"
                    value={ignoredWord}
                    onChange={(e) => setIgnoredWord(e.target.value)}
                  />
                  <Button
                    size="sm"
                    color="blue"
                    onClick={() => {
                      const w = ignoredWord.trim().toLowerCase();
                      if (!w || draft.ignoredForGrouping.includes(w)) return;
                      setDraft({
                        ...draft,
                        ignoredForGrouping: [...draft.ignoredForGrouping, w],
                      });
                      setIgnoredWord("");
                    }}
                  >
                    Add
                  </Button>
                </div>
                <div className="flex flex-wrap gap-2">
                  {draft.ignoredForGrouping.map((w) => (
                    <Badge key={w} color="warning" className="flex items-center gap-1.5">
                      <span>{w}</span>
                      <button
                        type="button"
                        className="ml-1 font-bold text-red-700 hover:text-red-900 dark:text-red-400 dark:hover:text-red-300"
                        onClick={() =>
                          setDraft({
                            ...draft,
                            ignoredForGrouping: draft.ignoredForGrouping.filter(
                              (item) => item !== w
                            ),
                          })
                        }
                      >
                        ×
                      </button>
                    </Badge>
                  ))}
                </div>
              </div>
            </div>
          </Tabs.Item>

          <Tabs.Item title="Manual Group / Split Rules">
            <div className="space-y-4">
              <div>
                <h4 className="mb-1 text-sm font-semibold text-gray-800 dark:text-neutral-200">
                  Always Group Together ({draft.alwaysGroup.length})
                </h4>
                {draft.alwaysGroup.length === 0 ? (
                  <p className="text-xs text-gray-500 dark:text-neutral-400">
                    No manual groups yet. Select 2+ rows in the table and click "Group Selected".
                  </p>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    {draft.alwaysGroup.map((grp, idx) => (
                      <Badge key={idx} color="success" className="flex items-center gap-1.5">
                        <span>{grp.join(" + ")}</span>
                        <button
                          type="button"
                          className="ml-1 font-bold text-red-700 hover:text-red-900 dark:text-red-400 dark:hover:text-red-300"
                          onClick={() =>
                            setDraft({
                              ...draft,
                              alwaysGroup: draft.alwaysGroup.filter((_, i) => i !== idx),
                            })
                          }
                        >
                          ×
                        </button>
                      </Badge>
                    ))}
                  </div>
                )}
              </div>

              <div>
                <h4 className="mb-1 text-sm font-semibold text-gray-800 dark:text-neutral-200">
                  Never Group Together ({draft.neverGroup.length})
                </h4>
                {draft.neverGroup.length === 0 ? (
                  <p className="text-xs text-gray-500 dark:text-neutral-400">
                    No exclusions yet. Click "Not the same" on any grouped row to split it.
                  </p>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    {draft.neverGroup.map((pair, idx) => (
                      <Badge key={idx} color="failure" className="flex items-center gap-1.5">
                        <span>{pair.join(" ≠ ")}</span>
                        <button
                          type="button"
                          className="ml-1 font-bold text-red-800 hover:text-red-950 dark:text-red-300 dark:hover:text-red-200"
                          onClick={() =>
                            setDraft({
                              ...draft,
                              neverGroup: draft.neverGroup.filter((_, i) => i !== idx),
                            })
                          }
                        >
                          ×
                        </button>
                      </Badge>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </Tabs.Item>
        </Tabs>
      </Modal.Body>
      <Modal.Footer>
        <Button color="blue" onClick={handleSave} disabled={saving}>
          {saving ? "Saving..." : "Save & Re-group"}
        </Button>
        <Button color="light" onClick={onClose}>
          Cancel
        </Button>
      </Modal.Footer>
    </Modal>
  );
}
