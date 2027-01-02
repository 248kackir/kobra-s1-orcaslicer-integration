# Moja konfiguracja: Micro Swiss FlowTech i zestaw stołu Funssor

[English](INSTALL-FLOWTECH.md) | **Polski**

Konfiguracja mojej drukarki. Jeśli Twoja ma dyszę 0.4 ze stali hartowanej i fabryczny stół, użyj [konfiguracji standardowej](INSTALL.pl.md).

## Drukarka

| Część | Czego używam |
|---|---|
| Drukarka | Anycubic Kobra S1 z ACE Pro |
| Hotend | Micro Swiss FlowTech, dysza 0.4 |
| Stół | zestaw Funssor (bed kit) |
| Oprogramowanie drukarki | Rinkhals `20261214_01_test`, włączony LAN Mode |
| Slicer | OrcaSlicer 2.5.5 na Windows |

Instalator konfiguruje tylko Orkę. Nie zmienia w drukarce żadnych ustawień hotendu ani stołu: najpierw zamontuj obie części według instrukcji ich producentów.

## Czym różni się od standardowej

- profil drukarki **Anycubic Kobra S1 0.4 FlowTech**,
- profile filamentów dostrojone na tej drukarce, w `profiles-flowtech/filaments`:

| Profil | Dysza | Przepływ | Pressure Advance (K) |
|---|---|---|---|
| Anycubic PLA @Kobra S1 0.4 HS | 210°C | 0.94 | z profilu fabrycznego |
| Anycubic PLA Matte @Kobra S1 0.4 HS | 215°C | 0.94 | 0.045 |
| Rosa3D Starter | 215°C | 0.94 | 0.045 |
| Professional Lab PETG-CF | 245°C | 0.98 | 0.05 |

Dwa pierwsze zastępują standardowe profile o tej samej nazwie. Nazwy zostają, bo wtyczka rozpoznaje profile po końcówce `@Kobra S1 0.4 HS`. Pozostałe profile filamentów, druku i suszenia są takie same jak w konfiguracji standardowej.

Traktuj te wartości jako punkt wyjścia. Przepływ i K zależą od konkretnej dyszy i szpuli.

## Instalacja

1. Dodaj w Orce drukarkę **Anycubic Kobra S1** (dysza 0.4), potem zamknij Orkę.
2. Na stronie repozytorium: **Code → Download ZIP**. Rozpakuj cały plik.
3. Kliknij dwa razy **`Install-FlowTech.cmd`** i wpisz adres IP drukarki.
4. Uruchom Orkę, pozwól wtyczce połączyć się z drukarką i wybierz **Anycubic Kobra S1 0.4 FlowTech**.
5. Przejdź [listę kontrolną](INSTALL.pl.md#6-sprawdzenie).

**Masz już konfigurację standardową?** Instalator nigdy nie nadpisuje profili, więc dwa profile PLA z tabeli zostałyby ze standardowymi wartościami. Najpierw usuń je w Orce, potem uruchom `Install-FlowTech.cmd`. Instalator wypisuje też pominięte profile.

### Instalacja ręczna

Postępuj według [instrukcji standardowej](INSTALL.pl.md#instalacja-ręczna), z dwiema zmianami:

- w kroku 3 zaimportuj `profiles/filaments`, `profiles/process` i `profiles/drying`, a potem `profiles-flowtech/printer` i `profiles-flowtech/filaments`, zgadzając się na zastąpienie profili o tej samej nazwie; `profiles/printer` pomiń,
- w kroku 4 wybierz **Anycubic Kobra S1 0.4 FlowTech**.

## Po wymianie hotendu lub stołu

Kalibruj w tej kolejności:

1. **Kompensacja drgań** na drukarce, bo zmieniła się ruchoma masa.
2. **Poziomowanie stołu** po dłuższym wygrzaniu w temperaturze druku. Ja wygrzewam 20 minut w 55°C.
3. **Przepływ** i **Pressure Advance** w menu Kalibracja w Orce, osobno dla każdego filamentu.

## Własne tagi RFID

Kody dla profili tej konfiguracji (opis pól jest w [README](README.pl.md#własne-tagi-rfid)):

| Profil | SKU | Type |
|---|---|---|
| Rosa3D Starter | `KS-ROSA3DSTARTER` | `PLA` |
| Professional Lab PETG-CF | `KS-PROFESSIONAL` | `PETG` |

Opcjonalna poprawka Rinkhals, rozwiązywanie problemów i odinstalowanie są takie same jak w [instrukcji standardowej](INSTALL.pl.md#5-poprawka-rinkhals-opcjonalna).
