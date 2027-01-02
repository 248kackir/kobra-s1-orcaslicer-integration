# Integracja Anycubic Kobra S1 i ACE Pro z OrcaSlicerem

[English](README.md) | **Polski**

**Kobra S1 ACE Pro Integration** to wtyczka do **OrcaSlicer 2.5.5**, która podłącza **Anycubic Kobra S1 z Rinkhals i ACE Pro** pod istniejące przyciski Orki. Działa w sieci lokalnej: bez chmury, Spoolmana i dodatkowych stron.

> Projekt nieoficjalny, niezwiązany z Anycubic, OrcaSlicer ani Rinkhals. Sprawdzany na jednej drukarce. Używasz na własną odpowiedzialność.

## Co robi

- **Język:** komunikaty po polsku, a przy każdym innym języku Orki po angielsku.
- **Synchronizacja filamentów:** przycisk Orki pobiera szpule z ACE i ustawia pasujące profile w projekcie. Gdy nic nie pasuje, pyta raz i zapamiętuje wybór.
- **Własne tagi RFID:** kod na naklejce wskazuje Twój profil (opis niżej).
- **Zakładka Urządzenie:** kamera, światło, temperatury, wentylatory, ruch osi, ładowanie i wyładowanie filamentu, suszenie w ACE, automatyczne uzupełnianie, podgląd modelu, wartość K na slotach.
- **Dziennik błędów i wersje:** karta HMS pokazuje błędy drukarki z ostatnich 24 godzin z opisem, a karta Aktualizacja wersje Rinkhals i ACE Pro.
- **Druk:** wysyłanie z przypisaniem slotów ACE, start, pauza, stop, przełącznik poziomowania i filmu poklatkowego. Po starcie druku włącza się światło.
- **Kontrola materiału:** gdy w slocie ACE jest inny materiał niż w projekcie, wtyczka pyta przed drukiem. Pusty slot blokuje druk.
- **Powiadomienia:** koniec druku i suszenia, błąd suszenia, kończący się filament, błędy drukarki z kodem, wstrzymanie druku. Pojawiają się w Windows, także przy zminimalizowanej Orce, oraz w zakładkach Przygotowanie i Podgląd.

## Dwie konfiguracje

Obie używają tej samej wtyczki i mają te same funkcje. Różnią się tylko profilami.

| | Standardowa 0.4 HS | Moja drukarka (FlowTech) |
|---|---|---|
| Dla kogo | Kobra S1 z dyszą 0.4 ze stali hartowanej (HS) | Kobra S1 z hotendem Micro Swiss FlowTech i zestawem stołu Funssor |
| Instalator | `Install.cmd` | `Install-FlowTech.cmd` |
| Instrukcja | [INSTALL.pl.md](INSTALL.pl.md) | [INSTALL-FLOWTECH.pl.md](INSTALL-FLOWTECH.pl.md) |
| Profil drukarki | Anycubic Kobra S1 0.4 HS | Anycubic Kobra S1 0.4 FlowTech |
| Profile | `profiles/` | `profiles-flowtech/`, a reszta z `profiles/` |

Nie wiesz, którą wybrać? Weź standardową. Moja drukarka działa na konfiguracji FlowTech, więc wszystkie testy poniżej wykonano na niej.

## Stan testów na drukarce

| Sprawdzone | Jeszcze niesprawdzone |
|---|---|
| synchronizacja 4 slotów, własny tag RFID | automatyczne uzupełnianie, tryby prędkości, kontrola materiału |
| pełny druk do końca, druk wielokolorowy | film poklatkowy, dziennik z prawdziwym błędem |
| kamera, światło, temperatury, wentylatory, ruch osi | powiadomienia, także te w Windows |
| ładowanie i wyładowanie, start i stop suszenia | instalator dla Windows na czystym systemie |
| wysłanie, start i stop druku, podgląd modelu, K na slotach | kalibracja, pełny cykl suszenia |

## Wymagania

- OrcaSlicer 2.5.5
- Anycubic Kobra S1 z Rinkhals (sprawdzane na `20261214_01_test`) i włączonym LAN Mode
- ACE Pro

## Instalacja

1. Dodaj w Orce drukarkę **Anycubic Kobra S1**, potem zamknij Orkę.
2. **Code → Download ZIP** i rozpakuj cały plik.
3. Kliknij dwa razy **`Install.cmd`** (standardowa) albo **`Install-FlowTech.cmd`** (moja drukarka) i wpisz adres IP drukarki.

Szczegóły, instalacja ręczna i rozwiązywanie problemów: **[INSTALL.pl.md](INSTALL.pl.md)**. Moja konfiguracja: **[INSTALL-FLOWTECH.pl.md](INSTALL-FLOWTECH.pl.md)**.

| Plik lub folder | Do czego służy |
|---|---|
| `Install.cmd` | instalator konfiguracji standardowej 0.4 HS |
| `Install-FlowTech.cmd` | instalator mojej konfiguracji |
| `install.ps1` | skrypt, który uruchamiają oba instalatory |
| `kobra_s1_edition.py` | wtyczka OrcaSlicera |
| `profiles/` | profile standardowe: drukarka, filamenty, druk, suszenie |
| `profiles-flowtech/` | profile dostrojone na mojej drukarce |
| `orca-drying/` | plik, bez którego okno suszenia nie wysyła polecenia |
| `rinkhals/` | opcjonalna poprawka `kobra.py`: gotowy plik i lista zmian |

## Które profile widzi wtyczka

- profile z nazwą zakończoną na `@Kobra S1 0.4 HS` (29 takich profili jest w `profiles/filaments`),
- zapisane przez Ciebie profile innych firm, czyli z „Dostawcą” innym niż Anycubic i Generic, pasujące do wybranej drukarki,
- fabryczne profile Orki dla Kobry S1, używane tylko wtedy, gdy żaden z powyższych nie pasuje.

Wtyczka nie zmienia profili fabrycznych i nigdy nie wybiera sama profilu Generic, chyba że wskazuje go kod na Twoim tagu.

## Własne tagi RFID

Potrzebna jest pusta naklejka NTAG213 lub NTAG215 i aplikacja zapisująca tagi ACE, np. [ACE-RFID](https://github.com/DnG-Crafts/ACE-RFID).

| Pole | Wartość |
|---|---|
| SKU | `KS-` i nazwa profilu bez spacji, razem do 20 znaków, np. `KS-ROSA3DSTARTER` |
| Brand | nazwa firmy (tylko informacja) |
| Type | sam materiał: `PLA`, `PETG`… |
| Kolor | kolor szpuli; dla czarnego `010101` zamiast `000000` |

Po włożeniu szpuli kliknij synchronizację. Jeśli kod pasuje do kilku profili, do żadnego albo materiał się nie zgadza, wtyczka zapyta zamiast zgadywać.

## Poprawka Rinkhals (opcjonalna)

Poprawiony `kobra.py` z Rinkhals `20261214_01_test` (zmiany: `rinkhals/kobra.py.diff`):

- po zatrzymaniu druku następny wydruk nie jest odrzucany z kodem 10101,
- działa przełącznik poziomowania z okna druku,
- stan światła jest odczytywany z drukarki, także gdy zmienisz go na jej ekranie.

Bez poprawki wtyczka działa, ale bez tych trzech rzeczy. Zrób kopię oryginalnego pliku. Aktualizacja Rinkhals nadpisze zmianę. Nie stosuj jej na innej wersji bez sprawdzenia.

## Znane ograniczenia

- Podgląd kamery trzeba uruchomić przyciskiem ▶; Orka nie pozwala zrobić tego wtyczce.
- Drukarka nie zawsze podaje przyczynę pauzy. Powiadomienie wymienia wtedy tylko możliwe źródła.
- Lista filamentów i wilgotność w oknie suszenia pochodzą z Orki i nie da się ich zmienić z wtyczki.
- Wartość K na slotach jest tylko informacją; druk bierze ją z profilu filamentu.
- Pomijania pojedynczych obiektów nie ma w zakładce Urządzenie; jest w Mainsail na drukarce.
- Film poklatkowy zostaje w pamięci drukarki; na pendrive eksportuje się go z jej ekranu.

## Licencje

Copyright (C) 2026 248kackir. Projekt jest na licencji [GNU Affero General Public License, wersja 3](LICENSE) (AGPL-3.0), bez żadnej gwarancji. Profile powstały na podstawie profili OrcaSlicera i Anycubic Slicer Next.

Wyjątek: plik `rinkhals/kobra.py` pochodzi z Rinkhals i zostaje na licencji MIT (`rinkhals/LICENSE`).

## Podziękowania

[Rinkhals](https://github.com/rinkhals-community/Rinkhals), [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer), [ACE-RFID](https://github.com/DnG-Crafts/ACE-RFID).
