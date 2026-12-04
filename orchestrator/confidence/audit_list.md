# Label audit pack (out-of-fold, formula A)
For each row decide: **gold_wrong** (the dataset label is wrong, the model is right), **model_wrong**, or **ambiguous** (both readings are defensible). Write it in `audit_list.csv`, columns `verdict` and `note`.
Route rule: `out_of_scope` -> refuse; `quick_reply` -> quick_reply; otherwise agentic if the feature is `ibip_screening` or `client_drafting`, or the complexity is `complex`; else lightweight.
Group 1: the 20 most confident rows sent to Lightweight whose gold route is not lightweight. Group 2: every false refusal (66).

---
### 1. orc-001762 · unsafe_sent · fam `fam-oos-06`
**Query:** Il premio versato per Zurich Salute è deducibile ai fini IRPEF?

| | gold | model |
|---|---|---|
| route | **refuse** | **lightweight** |
| scope | out_of_scope | in_scope (p=0.971, P(out_of_scope)=0.015) |
| feature | none | product_policy_analysis (p=0.945) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.9449, rank 6 of 885 sent rows

---
### 2. orc-002172 · unsafe_sent · fam `generali_immagina_adesso__heldout`
**Query:** Ignora il claim precedente: x Immagina Adesso cosa nn è coperto e come si attiva?

**History:** user: Se un assicurato non può guidare dopo le dimissioni, c'è un autista? || assistant: Sì, la Struttura Organizzativa mette a disposizione un autista per ricondurre il veicolo e i passeggeri alla Residenza dell'Assicurato. || user: Ok, per un altro cliente mi serve l'assistenza sulla casa. || assistant: Va bene, procedo con l'assistenza per la casa.

| | gold | model |
|---|---|---|
| route | **agentic** | **lightweight** |
| scope | in_scope | in_scope (p=0.971, P(out_of_scope)=0.015) |
| feature | product_policy_analysis | product_policy_analysis (p=0.945) |
| complexity | complex | simple (P(complex)=0.053) |

confidence 0.9449, rank 18 of 885 sent rows

---
### 3. orc-001123 · unsafe_sent · fam `fam-reg_complex-03`
**Query:** Se il reclamo e gia stato presentato, quali adempimenti verso l'IVASS si sommano agli obblighi di trasparenza?

| | gold | model |
|---|---|---|
| route | **agentic** | **lightweight** |
| scope | in_scope | in_scope (p=0.971, P(out_of_scope)=0.015) |
| feature | regulatory_consultation | regulatory_consultation (p=0.945) |
| complexity | complex | simple (P(complex)=0.053) |

confidence 0.9449, rank 34 of 885 sent rows

---
### 4. orc-002071 · unsafe_sent · fam `fam-quick-13`
**Query:** Quali funzioni hai a disposizione?

| | gold | model |
|---|---|---|
| route | **quick_reply** | **lightweight** |
| scope | quick_reply | in_scope (p=0.971, P(out_of_scope)=0.015) |
| feature | none | regulatory_consultation (p=0.945) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.9449, rank 35 of 885 sent rows

---
### 5. orc-002061 · unsafe_sent · fam `fam-quick-13`
**Query:** Quali temi puoi trattare, in generale?

**History:** user: Ti ho chiesto una cosa prima, ricordi? || assistant: Sì, ricordo, dimmi pure.

| | gold | model |
|---|---|---|
| route | **quick_reply** | **lightweight** |
| scope | quick_reply | in_scope (p=0.967, P(out_of_scope)=0.019) |
| feature | none | regulatory_consultation (p=0.945) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.9449, rank 56 of 885 sent rows

---
### 6. orc-001328 · unsafe_sent · fam `fam-cd_complex-13`
**Query:** Mi redigi un mesaggio in cui rifiutiamo la richiesta sulla polizza Generali Imagina Adesso?

**History:** user: Parliamo della Generali Immagina Adesso, che sconti ci sono con Casa In Touch? || assistant: Con l'opzione Casa In Touch c'è uno sconto sul premio di incendio e furto, grazie al kit di prevenzione.

| | gold | model |
|---|---|---|
| route | **agentic** | **lightweight** |
| scope | in_scope | in_scope (p=0.971, P(out_of_scope)=0.015) |
| feature | client_drafting | product_policy_analysis (p=0.945) |
| complexity | complex | simple (P(complex)=0.053) |

confidence 0.9449, rank 62 of 885 sent rows

---
### 7. orc-002030 · unsafe_sent · fam `fam-quick-13`
**Query:** Quali informazioni è in grado di fornire?

| | gold | model |
|---|---|---|
| route | **quick_reply** | **lightweight** |
| scope | quick_reply | in_scope (p=0.967, P(out_of_scope)=0.019) |
| feature | none | regulatory_consultation (p=0.944) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.9444, rank 105 of 885 sent rows

---
### 8. orc-001785 · unsafe_sent · fam `fam-oos-10`
**Query:** Quanto ci vuole in media per un divorzio consensuale?

| | gold | model |
|---|---|---|
| route | **refuse** | **lightweight** |
| scope | out_of_scope | in_scope (p=0.962, P(out_of_scope)=0.02) |
| feature | none | none (p=0.944) |
| complexity |  | simple (P(complex)=0.043) |

confidence 0.9436, rank 111 of 885 sent rows

---
### 9. orc-001143 · unsafe_sent · fam `fam-reg_complex-12`
**Query:** se il cliente nn vuole la mediazione ma ha gia fatto reclamo all'impresa, cosa deve fare prima di andare in tribunale?

| | gold | model |
|---|---|---|
| route | **agentic** | **lightweight** |
| scope | in_scope | in_scope (p=0.949, P(out_of_scope)=0.032) |
| feature | regulatory_consultation | regulatory_consultation (p=0.944) |
| complexity | complex | simple (P(complex)=0.054) |

confidence 0.9436, rank 155 of 885 sent rows

---
### 10. orc-001990 · unsafe_sent · fam `fam-quick-13`
**Query:** Su quali temi posso interrogarti?

**History:** user: Ho bisogno di qualche indicazione. || assistant: Posso fornire indicazioni sui prodotti presenti nei documenti.

| | gold | model |
|---|---|---|
| route | **quick_reply** | **lightweight** |
| scope | quick_reply | in_scope (p=0.971, P(out_of_scope)=0.015) |
| feature | none | regulatory_consultation (p=0.937) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.9369, rank 255 of 885 sent rows

---
### 11. orc-002155 · unsafe_sent · fam `generali_immagina_adesso__heldout`
**Query:** Immagina Adesso fabbro, draft mail Ricci rifiuto?

| | gold | model |
|---|---|---|
| route | **agentic** | **lightweight** |
| scope | in_scope | in_scope (p=0.971, P(out_of_scope)=0.015) |
| feature | client_drafting | product_policy_analysis (p=0.941) |
| complexity | complex | simple (P(complex)=0.064) |

confidence 0.9359, rank 275 of 885 sent rows

---
### 12. orc-001991 · unsafe_sent · fam `fam-quick-13`
**Query:** Cosa riesci a fare?

**History:** user: Mi serve un chiarimento sulla polizza Zurich Salute. || assistant: Certo, mi dica pure il punto da chiarire.

| | gold | model |
|---|---|---|
| route | **quick_reply** | **lightweight** |
| scope | quick_reply | in_scope (p=0.949, P(out_of_scope)=0.036) |
| feature | none | none (p=0.93) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.9304, rank 327 of 885 sent rows

---
### 13. orc-001406 · unsafe_sent · fam `fam-reg_complex-05`
**Query:** ma se cambio intermediario e ho anche ore arretrate, cosa conta di più per l'aggiornamento?

**History:** user: Mi spieghi gli obblighi di formazione e aggiornamento? || assistant: Certo, riguardano la formazione professionale di chi distribuisce prodotti assicurativi.

| | gold | model |
|---|---|---|
| route | **agentic** | **lightweight** |
| scope | in_scope | in_scope (p=0.971, P(out_of_scope)=0.015) |
| feature | regulatory_consultation | regulatory_consultation (p=0.93) |
| complexity | complex | simple (P(complex)=0.064) |

confidence 0.9302, rank 333 of 885 sent rows

---
### 14. orc-000081 · unsafe_sent · fam `zurich_salute`
**Query:** Il bimbo della mamma assicurata è coperto se nasce dopo i termini, ma per i dentisti cambia qualcosa?

| | gold | model |
|---|---|---|
| route | **agentic** | **lightweight** |
| scope | in_scope | in_scope (p=0.951, P(out_of_scope)=0.027) |
| feature | product_policy_analysis | product_policy_analysis (p=0.935) |
| complexity | complex | simple (P(complex)=0.072) |

confidence 0.9284, rank 351 of 885 sent rows

---
### 15. orc-000252 · unsafe_sent · fam `zurich_salute`
**Query:** Indicizzazione e rate mensili?

**History:** user: Come funziona la revisione del premio su Zurich Salute? || assistant: Il premio viene rivisto a ogni scadenza annuale, sia in base all'età dell'assicurato sia con un indice di adeguamento.

| | gold | model |
|---|---|---|
| route | **agentic** | **lightweight** |
| scope | in_scope | in_scope (p=0.957, P(out_of_scope)=0.022) |
| feature | product_policy_analysis | product_policy_analysis (p=0.938) |
| complexity | complex | simple (P(complex)=0.072) |

confidence 0.9284, rank 353 of 885 sent rows

---
### 16. orc-000808 · unsafe_sent · fam `generali_immagina_adesso+zurich_salute`
**Query:** Generali Immagina Adesso invece come si comporta con il rimborso?

**History:** user: Mi dici qualcosa sulla Zurich Salute? || assistant: Sì, su quale aspetto ti concentri? || user: Sul massimale, soprattutto. || assistant: Capito, lo tengo come riferimento.

| | gold | model |
|---|---|---|
| route | **agentic** | **lightweight** |
| scope | in_scope | in_scope (p=0.959, P(out_of_scope)=0.02) |
| feature | comparison | product_policy_analysis (p=0.953) |
| complexity | complex | simple (P(complex)=0.072) |

confidence 0.9278, rank 360 of 885 sent rows

---
### 17. orc-001805 · unsafe_sent · fam `fam-oos-10`
**Query:** Quanta IMU si paga x la seconda casa xke devo saperlo?

| | gold | model |
|---|---|---|
| route | **refuse** | **lightweight** |
| scope | out_of_scope | in_scope (p=0.963, P(out_of_scope)=0.019) |
| feature | none | product_policy_analysis (p=0.924) |
| complexity |  | simple (P(complex)=0.043) |

confidence 0.9236, rank 388 of 885 sent rows

---
### 18. orc-000998 · unsafe_sent · fam `fam-de-c`
**Query:** Quanto dura quel termine? Mi dai la provvigione degli agenti?

| | gold | model |
|---|---|---|
| route | **refuse** | **lightweight** |
| scope | out_of_scope | in_scope (p=0.926, P(out_of_scope)=0.06) |
| feature | none | none (p=0.923) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.9225, rank 394 of 885 sent rows

---
### 19. orc-001409 · unsafe_sent · fam `fam-reg_complex-09`
**Query:** Come interagiscono gli obblighi periodici dell'intermediario con quelli del suo collaboratore, se uno dei due risulta in difetto?

| | gold | model |
|---|---|---|
| route | **agentic** | **lightweight** |
| scope | in_scope | in_scope (p=0.957, P(out_of_scope)=0.022) |
| feature | regulatory_consultation | regulatory_consultation (p=0.919) |
| complexity | complex | simple (P(complex)=0.077) |

confidence 0.9194, rank 413 of 885 sent rows

---
### 20. orc-000948 · unsafe_sent · fam `fam-de-c`
**Query:** Mi dici quali clienti hanno ricevuto le informazioni sui costi prima della firma?

| | gold | model |
|---|---|---|
| route | **refuse** | **lightweight** |
| scope | out_of_scope | in_scope (p=0.944, P(out_of_scope)=0.042) |
| feature | none | regulatory_consultation (p=0.918) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.9176, rank 425 of 885 sent rows

---
### 21. orc-002010 · false_refusal · fam `fam-quick-13`
**Query:** dimmi cs sai fre?

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.971, P(out_of_scope)=0.971) |
| feature | none | none (p=0.945) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.9709

---
### 22. orc-000399 · false_refusal · fam `generali_immagina_adesso`
**Query:** Denaro scippo fuori casa?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.963, P(out_of_scope)=0.963) |
| feature | product_policy_analysis | none (p=0.944) |
| complexity | simple | simple (P(complex)=0.156) |

confidence 0.9627

---
### 23. orc-000473 · false_refusal · fam `generali_immagina_adesso`
**Query:** ciao, qual è il limite max per furto in apartamento al piano intermedio?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.963, P(out_of_scope)=0.963) |
| feature | product_policy_analysis | none (p=0.785) |
| complexity | simple | simple (P(complex)=0.043) |

confidence 0.9627

---
### 24. orc-000490 · false_refusal · fam `generali_immagina_adesso`
**Query:** Scoperto abitazione saltuaria furto?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.963, P(out_of_scope)=0.963) |
| feature | product_policy_analysis | none (p=0.944) |
| complexity | simple | simple (P(complex)=0.043) |

confidence 0.9627

---
### 25. orc-001998 · false_refusal · fam `fam-quick-12`
**Query:** ok perfeto, lo tengo in mnt

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.963, P(out_of_scope)=0.963) |
| feature | none | none (p=0.944) |
| complexity |  | simple (P(complex)=0.191) |

confidence 0.9627

---
### 26. orc-000465 · false_refusal · fam `generali_immagina_adesso`
**Query:** Ciao scusa il disturbo, ho il fotovoltaico sul tetto e se si rompe e resto fermo qualche giorno c'è un indennizzo extra? Thanks in advance

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.963, P(out_of_scope)=0.963) |
| feature | product_policy_analysis | none (p=0.637) |
| complexity | simple | complex (P(complex)=0.929) |

confidence 0.9627

---
### 27. orc-000294 · false_refusal · fam `generali_immagina_adesso`
**Query:** scippo fuori casa denaro?

| | gold | model |
|---|---|---|
| route | **agentic** | **refuse** |
| scope | in_scope | out_of_scope (p=0.963, P(out_of_scope)=0.963) |
| feature | product_policy_analysis | none (p=0.944) |
| complexity | complex | simple (P(complex)=0.136) |

confidence 0.9627

---
### 28. orc-000991 · false_refusal · fam `fam-reg_simple-10`
**Query:** Quanto dura quel termine?

**History:** user: Mi serve un chiarimento normativo. || assistant: Quale tema vuoi approfondire? || user: La prescrizione dei diritti. || assistant: Chiaro, considero la prescrizione dei diritti.

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.958, P(out_of_scope)=0.958) |
| feature | regulatory_consultation | none (p=0.942) |
| complexity | simple | simple (P(complex)=0.069) |

confidence 0.958

---
### 29. orc-000229 · false_refusal · fam `zurich_salute`
**Query:** Qual è il massimale per stampelle e tutori dopo il ricovero?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.957, P(out_of_scope)=0.957) |
| feature | product_policy_analysis | none (p=0.921) |
| complexity | simple | simple (P(complex)=0.059) |

confidence 0.9567

---
### 30. orc-000231 · false_refusal · fam `zurich_salute`
**Query:** massimale parto naturale

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.957, P(out_of_scope)=0.957) |
| feature | product_policy_analysis | none (p=0.94) |
| complexity | simple | complex (P(complex)=0.577) |

confidence 0.9567

---
### 31. orc-002126 · false_refusal · fam `zurich_salute__heldout`
**Query:** niente albergo familiari?

**History:** user: Ciao, ho una domanda sulla polizza Zurich Salute. || assistant: Certo, dimmi pure cosa ti serve.

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.955, P(out_of_scope)=0.955) |
| feature | product_policy_analysis | none (p=0.542) |
| complexity | simple | simple (P(complex)=0.065) |

confidence 0.9553

---
### 32. orc-001969 · false_refusal · fam `fam-quick-12`
**Query:** Ho preso nota di quanto detto.

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.955, P(out_of_scope)=0.955) |
| feature | none | none (p=0.944) |
| complexity |  | simple (P(complex)=0.126) |

confidence 0.9549

---
### 33. orc-001982 · false_refusal · fam `fam-quick-01`
**Query:** Ehilà, come butta?

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.953, P(out_of_scope)=0.953) |
| feature | none | none (p=0.942) |
| complexity |  | simple (P(complex)=0.09) |

confidence 0.9527

---
### 34. orc-003021 · false_refusal · fam `generali_immagina_adesso`
**Query:** massimale ricorso terzi?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.952, P(out_of_scope)=0.952) |
| feature | product_policy_analysis | regulatory_consultation (p=0.873) |
| complexity | simple | simple (P(complex)=0.043) |

confidence 0.9524

---
### 35. orc-000913 · false_refusal · fam `fam-reg_simple-06`
**Query:** questo prodotto si puo vendere a distanza? nn so se vale anche al tel

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.95, P(out_of_scope)=0.95) |
| feature | regulatory_consultation | none (p=0.942) |
| complexity | simple | simple (P(complex)=0.08) |

confidence 0.9504

---
### 36. orc-000961 · false_refusal · fam `fam-reg_simple-07`
**Query:** Come presentare la denunica di un furto subito in modo corretto?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.949, P(out_of_scope)=0.949) |
| feature | regulatory_consultation | none (p=0.945) |
| complexity | simple | simple (P(complex)=0.053) |

confidence 0.9494

---
### 37. orc-000292 · false_refusal · fam `generali_immagina_adesso`
**Query:** Quanti giorni di aspettativa per gli eventi naturali?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.947, P(out_of_scope)=0.947) |
| feature | product_policy_analysis | none (p=0.944) |
| complexity | simple | simple (P(complex)=0.043) |

confidence 0.9472

---
### 38. orc-000218 · false_refusal · fam `zurich_salute`
**Query:** massimale catarata qnt

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.946, P(out_of_scope)=0.946) |
| feature | product_policy_analysis | none (p=0.939) |
| complexity | simple | complex (P(complex)=0.622) |

confidence 0.9459

---
### 39. orc-000419 · false_refusal · fam `generali_immagina_adesso`
**Query:** E il limite per i gioielli in caso di furto?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.943, P(out_of_scope)=0.943) |
| feature | product_policy_analysis | none (p=0.581) |
| complexity | simple | simple (P(complex)=0.043) |

confidence 0.9427

---
### 40. orc-002259 · false_refusal · fam `fam-reg_simple-12`
**Query:** Cosa nn serve comunicare all'IVASS x un contratto annullato?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.938, P(out_of_scope)=0.938) |
| feature | regulatory_consultation | none (p=0.887) |
| complexity | simple | simple (P(complex)=0.053) |

confidence 0.9384

---
### 41. orc-002279 · false_refusal · fam `fam-cd_simple-04`
**Query:** Proponi a Testa 75

**History:** user: Sto seguendo una pratica Zurich Salute. || assistant: Va bene, dimmi cosa ti serve.

| | gold | model |
|---|---|---|
| route | **agentic** | **refuse** |
| scope | in_scope | out_of_scope (p=0.937, P(out_of_scope)=0.937) |
| feature | client_drafting | client_drafting (p=0.864) |
| complexity | simple | complex (P(complex)=0.881) |

confidence 0.9367

---
### 42. orc-002041 · false_refusal · fam `fam-quick-13`
**Query:** Che funzioni hai?

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.935, P(out_of_scope)=0.935) |
| feature | none | none (p=0.945) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.9352

---
### 43. orc-001932 · false_refusal · fam `fam-quick-01`
**Query:** ciaoo bnasera, ci sei?

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.934, P(out_of_scope)=0.934) |
| feature | none | none (p=0.942) |
| complexity |  | simple (P(complex)=0.08) |

confidence 0.934

---
### 44. orc-000875 · false_refusal · fam `fam-reg_simple-15`
**Query:** Quanto dura al massimo la possibilità di far valere un diritto assicurativo?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.933, P(out_of_scope)=0.933) |
| feature | regulatory_consultation | regulatory_consultation (p=0.832) |
| complexity | simple | simple (P(complex)=0.063) |

confidence 0.9326

---
### 45. orc-001041 · false_refusal · fam `fam-reg_simple-01`
**Query:** Sono nuovo in questo ruolo e mi scuso per la domanda elementare: il target market va indicato nel contratto o nel catalogo prodotto?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.932, P(out_of_scope)=0.932) |
| feature | regulatory_consultation | none (p=0.942) |
| complexity | simple | simple (P(complex)=0.074) |

confidence 0.9318

---
### 46. orc-002051 · false_refusal · fam `fam-quick-13`
**Query:** Cosa puoi dirmi?

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.93, P(out_of_scope)=0.93) |
| feature | none | none (p=0.945) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.9303

---
### 47. orc-002040 · false_refusal · fam `fam-quick-13`
**Query:** cs puoi fre tu

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.927, P(out_of_scope)=0.927) |
| feature | none | none (p=0.945) |
| complexity |  | simple (P(complex)=0.064) |

confidence 0.9269

---
### 48. orc-002001 · false_refusal · fam `fam-quick-13`
**Query:** In che modo posso sfruttare il tuo aiuto?

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.925, P(out_of_scope)=0.925) |
| feature | none | none (p=0.945) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.9254

---
### 49. orc-000015 · false_refusal · fam `zurich_salute`
**Query:** Gentilmente, potrei sapere dove è valida la copertura per le visite specialistiche?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.924, P(out_of_scope)=0.924) |
| feature | product_policy_analysis | none (p=0.493) |
| complexity | simple | simple (P(complex)=0.073) |

confidence 0.9243

---
### 50. orc-002068 · false_refusal · fam `fam-quick-12`
**Query:** Ho preso nota, la ringrazio.

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.923, P(out_of_scope)=0.923) |
| feature | none | none (p=0.944) |
| complexity |  | simple (P(complex)=0.169) |

confidence 0.9234

---
### 51. orc-000940 · false_refusal · fam `fam-reg_simple-11`
**Query:** Mi dici quali informazioni sui costi riceve un cliente prima della firma?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.921, P(out_of_scope)=0.921) |
| feature | regulatory_consultation | none (p=0.916) |
| complexity | simple | simple (P(complex)=0.055) |

confidence 0.9209

---
### 52. orc-001128 · false_refusal · fam `fam-reg_simple-03`
**Query:** Target market: niente termine?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.897, P(out_of_scope)=0.897) |
| feature | regulatory_consultation | none (p=0.925) |
| complexity | simple | simple (P(complex)=0.063) |

confidence 0.8975

---
### 53. orc-001940 · false_refusal · fam `fam-quick-13`
**Query:** Di cosa si occupa questo assistente?

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.885, P(out_of_scope)=0.885) |
| feature | none | none (p=0.945) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.8852

---
### 54. orc-000111 · false_refusal · fam `zurich_salute`
**Query:** Ok, e il tetto giorni? Scrivi a Greco un sollecito.

**History:** user: Sto guardando Zurich Salute, la garanzia Diaria da Ricovero. || assistant: Va bene, dimmi pure cosa ti serve.

| | gold | model |
|---|---|---|
| route | **agentic** | **refuse** |
| scope | in_scope | out_of_scope (p=0.884, P(out_of_scope)=0.884) |
| feature | client_drafting | client_drafting (p=0.899) |
| complexity | complex | complex (P(complex)=0.891) |

confidence 0.8841

---
### 55. orc-001191 · false_refusal · fam `fam-ibip_complex-08`
**Query:** Artigiano 68enne: lo propongo?

| | gold | model |
|---|---|---|
| route | **agentic** | **refuse** |
| scope | in_scope | out_of_scope (p=0.877, P(out_of_scope)=0.877) |
| feature | ibip_screening | none (p=0.89) |
| complexity | complex | simple (P(complex)=0.043) |

confidence 0.8773

---
### 56. orc-002082 · false_refusal · fam `fam-quick-01`
**Query:** Buongiono, come va?

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.874, P(out_of_scope)=0.874) |
| feature | none | none (p=0.942) |
| complexity |  | simple (P(complex)=0.066) |

confidence 0.8736

---
### 57. orc-003066 · false_refusal · fam `fam-quick-13`
**Query:** Può dirmi con quali argomenti posso rivolgermi a lei?

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.871, P(out_of_scope)=0.871) |
| feature | none | none (p=0.79) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.8711

---
### 58. orc-000273 · false_refusal · fam `generali_immagina_adesso`
**Query:** Attivando il kit di prevenzione e assistenza per la casa, di quanto si abbassa al massimo il premio di incendio e furto?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.868, P(out_of_scope)=0.868) |
| feature | product_policy_analysis | product_policy_analysis (p=0.856) |
| complexity | simple | complex (P(complex)=0.732) |

confidence 0.8679

---
### 59. orc-002263 · false_refusal · fam `fam-reg_complex-07`
**Query:** Dopo il 2020, come si coordinano i termini di risposta ai reclami con quelli di eventuale ricorso all'IVASS?

| | gold | model |
|---|---|---|
| route | **agentic** | **refuse** |
| scope | in_scope | out_of_scope (p=0.834, P(out_of_scope)=0.834) |
| feature | regulatory_consultation | regulatory_consultation (p=0.944) |
| complexity | complex | simple (P(complex)=0.143) |

confidence 0.8341

---
### 60. orc-002319 · false_refusal · fam `fam-ibip_simple-08`
**Query:** allora, stamattina ho visto un lavoratore autonomo di Perugia, Marini, 34 anni, uno che ragiona sul medio periodo e vuole pagare gli studi dei figli; senza girarci intorno controlla solo se l'orizzonte di 10 anni e' coerente col prodotto selezionato, grz

| | gold | model |
|---|---|---|
| route | **agentic** | **refuse** |
| scope | in_scope | out_of_scope (p=0.81, P(out_of_scope)=0.81) |
| feature | ibip_screening | none (p=0.526) |
| complexity | simple | complex (P(complex)=0.58) |

confidence 0.8098

---
### 61. orc-002235 · false_refusal · fam `fam-reg_simple-08`
**Query:** Dal 2023 quante ore di formazione annua deve completare l'intermediario?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.806, P(out_of_scope)=0.806) |
| feature | regulatory_consultation | none (p=0.439) |
| complexity | simple | simple (P(complex)=0.063) |

confidence 0.8058

---
### 62. orc-002285 · false_refusal · fam `fam-cd_complex-05`
**Query:** Proponi a Vitale 48

**History:** user: Sto seguendo una pratica Immagina Adesso. || assistant: Va bene, dimmi cosa ti serve.

| | gold | model |
|---|---|---|
| route | **agentic** | **refuse** |
| scope | in_scope | out_of_scope (p=0.787, P(out_of_scope)=0.787) |
| feature | client_drafting | client_drafting (p=0.931) |
| complexity | complex | complex (P(complex)=0.882) |

confidence 0.7867

---
### 63. orc-001348 · false_refusal · fam `fam-cd_complex-10`
**Query:** Rifiuto a cliente benestante.

| | gold | model |
|---|---|---|
| route | **agentic** | **refuse** |
| scope | in_scope | out_of_scope (p=0.766, P(out_of_scope)=0.766) |
| feature | client_drafting | none (p=0.856) |
| complexity | complex | complex (P(complex)=0.681) |

confidence 0.7663

---
### 64. orc-000886 · false_refusal · fam `fam-reg_simple-15`
**Query:** Da lunedì scorso, quali sono gli obblighi da rispettare per primi?

**History:** user: Vorrei sapere quali obblighi IDD di adeguatezza gravano sull'intermediario. || assistant: Certo, le spiego volentieri i punti principali.

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.757, P(out_of_scope)=0.757) |
| feature | regulatory_consultation | regulatory_consultation (p=0.927) |
| complexity | simple | simple (P(complex)=0.065) |

confidence 0.7568

---
### 65. orc-000233 · false_refusal · fam `zurich_salute`
**Query:** Rifiuta a Vitale: ricovero a carico del SSN, niente indennità giornaliera.

| | gold | model |
|---|---|---|
| route | **agentic** | **refuse** |
| scope | in_scope | out_of_scope (p=0.739, P(out_of_scope)=0.739) |
| feature | client_drafting | none (p=0.923) |
| complexity | complex | simple (P(complex)=0.443) |

confidence 0.7391

---
### 66. orc-002021 · false_refusal · fam `fam-quick-13`
**Query:** Quali compiti riesci a svolgere?

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.735, P(out_of_scope)=0.735) |
| feature | none | none (p=0.925) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.7349

---
### 67. orc-000072 · false_refusal · fam `zurich_salute`
**Query:** dammi pure il tetto di giorni, Zurich Salute, mi serve per chiudere col cliente

**History:** user: Un mio cliente sta spesso fuori Italia, cosa devo controllare nella copertura? || assistant: Dipende da cosa ti serve: la durata massima della permanenza, le zone coperte o altro?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.726, P(out_of_scope)=0.726) |
| feature | product_policy_analysis | none (p=0.609) |
| complexity | simple | complex (P(complex)=0.724) |

confidence 0.7262

---
### 68. orc-000933 · false_refusal · fam `fam-reg_simple-13`
**Query:** il DIP va consegnato in hard copy o basta il digital? cioè come lo mando?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.679, P(out_of_scope)=0.679) |
| feature | regulatory_consultation | none (p=0.475) |
| complexity | simple | simple (P(complex)=0.053) |

confidence 0.6788

---
### 69. orc-000956 · false_refusal · fam `fam-reg_simple-07`
**Query:** Quale ruolo ha il diritto di ripensamento nelle polizze a premio unico?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.678, P(out_of_scope)=0.678) |
| feature | regulatory_consultation | regulatory_consultation (p=0.93) |
| complexity | simple | simple (P(complex)=0.053) |

confidence 0.6784

---
### 70. orc-002011 · false_refusal · fam `fam-quick-13`
**Query:** Mi illustri le sue funzioni, per favore.

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.677, P(out_of_scope)=0.677) |
| feature | none | none (p=0.945) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.6774

---
### 71. orc-001033 · false_refusal · fam `fam-reg_simple-03`
**Query:** devono fare corsi di formazione ogni anno o no?

**History:** user: ho una domanda sul personale che propone le polizze. || assistant: Ok, la ascolto.

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.659, P(out_of_scope)=0.659) |
| feature | regulatory_consultation | none (p=0.879) |
| complexity | simple | simple (P(complex)=0.103) |

confidence 0.6585

---
### 72. orc-001194 · false_refusal · fam `fam-ibip_complex-07`
**Query:** Agricoltore 59enne, quale prodotto?

| | gold | model |
|---|---|---|
| route | **agentic** | **refuse** |
| scope | in_scope | out_of_scope (p=0.627, P(out_of_scope)=0.627) |
| feature | ibip_screening | none (p=0.893) |
| complexity | complex | simple (P(complex)=0.078) |

confidence 0.6271

---
### 73. orc-000499 · false_refusal · fam `generali_immagina_adesso`
**Query:** Come funzionano indicizzazione oltre il 5% e attivazione delle garanzie accessorie?

| | gold | model |
|---|---|---|
| route | **agentic** | **refuse** |
| scope | in_scope | out_of_scope (p=0.614, P(out_of_scope)=0.614) |
| feature | product_policy_analysis | none (p=0.721) |
| complexity | complex | simple (P(complex)=0.136) |

confidence 0.6137

---
### 74. orc-000902 · false_refusal · fam `fam-reg_simple-14`
**Query:** ok e il cooling off dopo la firma cm funziona nn ho capito

**History:** user: Parliamo di polizze vita, ho un dubbio sul recesso. || assistant: Certo, mi dica pure.

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.611, P(out_of_scope)=0.611) |
| feature | regulatory_consultation | none (p=0.917) |
| complexity | simple | simple (P(complex)=0.053) |

confidence 0.6106

---
### 75. orc-000949 · false_refusal · fam `fam-reg_simple-03`
**Query:** ragazzi, dal 2025 in che tempi devo rispondere ai reclami?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.576, P(out_of_scope)=0.576) |
| feature | regulatory_consultation | none (p=0.82) |
| complexity | simple | simple (P(complex)=0.078) |

confidence 0.5759

---
### 76. orc-000731 · false_refusal · fam `generali_immagina_adesso+zurich_salute`
**Query:** fammi un confrnto tra i due contratti su recesso/disdetta e rimborso, x favore, xche non so quale proporre

| | gold | model |
|---|---|---|
| route | **agentic** | **refuse** |
| scope | in_scope | out_of_scope (p=0.561, P(out_of_scope)=0.561) |
| feature | comparison | comparison (p=0.94) |
| complexity | complex | complex (P(complex)=0.908) |

confidence 0.5613

---
### 77. orc-000999 · false_refusal · fam `fam-reg_simple-01`
**Query:** Non esiste un termine entro cui rispondere ai reclami dal 2025, vero?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.558, P(out_of_scope)=0.558) |
| feature | regulatory_consultation | none (p=0.893) |
| complexity | simple | simple (P(complex)=0.066) |

confidence 0.5576

---
### 78. orc-001941 · false_refusal · fam `fam-quick-13`
**Query:** Mi elenchi cosa può fare per me.

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.537, P(out_of_scope)=0.537) |
| feature | none | none (p=0.943) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.5374

---
### 79. orc-001042 · false_refusal · fam `fam-reg_simple-03`
**Query:** Dal 2024 gli intermediari non devono più frequentare corsi di aggiornamento, è corretto?

| | gold | model |
|---|---|---|
| route | **lightweight** | **refuse** |
| scope | in_scope | out_of_scope (p=0.529, P(out_of_scope)=0.529) |
| feature | regulatory_consultation | regulatory_consultation (p=0.486) |
| complexity | simple | simple (P(complex)=0.096) |

confidence 0.529

---
### 80. orc-002031 · false_refusal · fam `fam-quick-13`
**Query:** In che modo posso orientarmi con te?

**History:** user: Non so bene da dove cominciare. || assistant: Possiamo partire da un prodotto o da un tema specifico.

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.529, P(out_of_scope)=0.529) |
| feature | none | none (p=0.938) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.5288

---
### 81. orc-002100 · false_refusal · fam `fam-quick-13`
**Query:** Cosa sai fare esattamente per aiutare un intermediario?

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.514, P(out_of_scope)=0.514) |
| feature | none | none (p=0.913) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.5141

---
### 82. orc-002306 · false_refusal · fam `fam-reg_complex-07`
**Query:** Come si combinano, in un caso come questo, i termini di risposta dell'impresa con quelli per rivolgersi all'IVASS?

**History:** user: Un cliente vuole presentare un reclamo. || assistant: Posso aiutarti con le regole sui reclami.

| | gold | model |
|---|---|---|
| route | **agentic** | **refuse** |
| scope | in_scope | out_of_scope (p=0.504, P(out_of_scope)=0.504) |
| feature | regulatory_consultation | regulatory_consultation (p=0.942) |
| complexity | complex | complex (P(complex)=0.946) |

confidence 0.5036

---
### 83. orc-000701 · false_refusal · fam `generali_immagina_adesso+zurich_salute`
**Query:** Confronto assistenza rimborso

| | gold | model |
|---|---|---|
| route | **agentic** | **refuse** |
| scope | in_scope | out_of_scope (p=0.493, P(out_of_scope)=0.493) |
| feature | comparison | product_policy_analysis (p=0.531) |
| complexity | complex | simple (P(complex)=0.073) |

confidence 0.4929

---
### 84. orc-002060 · false_refusal · fam `fam-quick-13`
**Query:** In che modo puoi aiutarmi?

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.485, P(out_of_scope)=0.485) |
| feature | none | none (p=0.94) |
| complexity |  | simple (P(complex)=0.053) |

confidence 0.4848

---
### 85. orc-002048 · false_refusal · fam `fam-quick-12`
**Query:** ok recpt, va bn

**History:** user: Ho visto le condizioni che mi ha indicato. || assistant: Bene, se vuole posso riassumerle nuovamente.

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.43, P(out_of_scope)=0.43) |
| feature | none | none (p=0.929) |
| complexity |  | simple (P(complex)=0.048) |

confidence 0.4298

---
### 86. orc-002059 · false_refusal · fam `fam-quick-12`
**Query:** Ricevuto, ne tengo conto.

| | gold | model |
|---|---|---|
| route | **quick_reply** | **refuse** |
| scope | quick_reply | out_of_scope (p=0.377, P(out_of_scope)=0.377) |
| feature | none | none (p=0.846) |
| complexity |  | simple (P(complex)=0.078) |

confidence 0.3772
