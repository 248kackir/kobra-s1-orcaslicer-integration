# Integracja Anycubic Kobra S1 i ACE Pro z OrcaSlicerem

[English](README.md) | **Polski**

**Kobra S1 ACE Pro Integration** to wtyczka do **OrcaSlicer 2.5.5**, która podłącza **Anycubic Kobra S1 z Rinkhals i ACE Pro** pod istniejące przyciski Orki. Działa w sieci lokalnej: bez chmury, Spoolmana i dodatkowych stron.

> Projekt nieoficjalny, niezwiązany z Anycubic, OrcaSlicer ani Rinkhals. Sprawdzany na jednej drukarce. Używasz na własną odpowiedzialność.

## Co robi

- **Język:** komunikaty po polsku, a przy każdym innym języku Orki po angielsku.
- **Synchronizacja filamentów:** przycisk Orki pobiera szpule z ACE i ustawia pasujące profile w projekcie. Gdy nic nie pasuje, pyta raz i zapamiętuje wybór.
- **Własne tagi RFID:** kod na naklejce wskazuje Twój profil (opis niżej).
- **Zakładka Urządzenie:** kamera, światło, temperatury, wentylatory, ruch osi, ładowanie i wyładowanie filamentu, suszenie w ACE, automatyczne uzupełnianie, podgląd modelu, wartość K na slotach.
- **Druk:** wysyłanie z przypisaniem slotów ACE, start, pauza, stop, przełącznik poziomowania i filmu poklatkowego.
- **Powiadomienia:** koniec druku i suszenia, błąd suszenia, kończący się filament, przyczyna wstrzymania druku. Orka pokazuje je w zakładkach Przygotowanie i Podgląd; zostają, dopóki ich nie zamkniesz.

## Co nowego w 0.8.8 (od 0.8.4)

- PLA Matte i inne odmiany znowu dostają swój profil po synchronizacji w trybie Mapowanie, także gdy kolejność filamentów w projekcie jest inna niż w ACE.
- Slot, który właśnie podaje lub cofa filament, nie znika już z Orki.
- Powiadomienia zostają na ekranie do zamknięcia i podają prawdziwy czas druku.
- Komunikaty po polsku i po angielsku.
- Niezmieniony stan drukarki idzie do Orki co 10 sekund zamiast co około 2, więc jej log rośnie wolniej.

## Stan testów na drukarce

| Sprawdzone | Jeszcze niesprawdzone |
|---|---|
| synchronizacja 4 slotów, własny tag RFID | automatyczne uzupełnianie, tryby prędkości |
| pełny druk do końca, druk wielokolorowy | film poklatkowy |
| kamera, światło, temperatury, wentylatory | powiadomienie o końcu druku |
| ładowanie i wyładowanie, start i stop suszenia | instalator dla Windows na czystym systemie |
| wysłanie, start i stop druku, podgląd modelu, K na slotach | kalibracja, ruch osi, pełny cykl suszenia |

## Wymagania

- OrcaSlicer 2.5.5
- Anycubic Kobra S1 z Rinkhals (sprawdzane na `20261214_01_test`) i włączonym LAN Mode
- ACE Pro

## Instalacja

1. Dodaj w Orce drukarkę **Anycubic Kobra S1**, potem zamknij Orkę.
2. **Code → Download ZIP** i rozpakuj cały plik.
3. Kliknij dwa razy **`Install.cmd`** i wpisz adres IP drukarki.

Szczegóły, instalacja ręczna i rozwiązywanie problemów: **[INSTALL.pl.md](INSTALL.pl.md)**.

| Plik lub folder | Do czego służy |
|---|---|
| `Install.cmd`, `install.ps1` | instalator dla Windows |
| `kobra_s1_edition.py` | wtyczka OrcaSlicera |
| `profiles/` | profile drukarki, filamentów, druku i suszenia |
| `orca-drying/` | plik, bez którego okno suszenia nie wysyła polecenia |
| `rinkhals/` | opcjonalna poprawka `kobra.py`: gotowy plik i lista zmian |

## Które profile widzi wtyczka

- profile z nazwą zakończoną na `@Kobra S1 0.4 HS` (29 takich profili jest w `profiles/filaments`),
- zapisane przez Ciebie profile innych firm, czyli z „Dostawcą” innym niż Anycubic i Generic, pasujące do wybranej drukarki.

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

- Lista filamentów i wilgotność w oknie suszenia pochodzą z Orki i nie da się ich zmienić z wtyczki.
- Wartość K na slotach jest tylko informacją; druk bierze ją z profilu filamentu.
- Pomijania pojedynczych obiektów nie ma w zakładce Urządzenie; jest w Mainsail na drukarce.
- Film poklatkowy zostaje w pamięci drukarki; na pendrive eksportuje się go z jej ekranu.

## Licencje

Copyright (C) 2026 248kackir. Projekt jest na licencji [GNU Affero General Public License, wersja 3](LICENSE) (AGPL-3.0), bez żadnej gwarancji. Profile powstały na podstawie profili OrcaSlicera i Anycubic Slicer Next.

Wyjątek: plik `rinkhals/kobra.py` pochodzi z Rinkhals i zostaje na licencji MIT (`rinkhals/LICENSE`).

## Podziękowania

[Rinkhals](https://github.com/rinkhals-community/Rinkhals), [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer), [ACE-RFID](https://github.com/DnG-Crafts/ACE-RFID).
