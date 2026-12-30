# Kobra S1 Edition

Wtyczka do **OrcaSlicer 2.5.5**, która podłącza **Anycubic Kobra S1 z Rinkhals i ACE Pro** pod istniejące przyciski Orki. Działa w sieci lokalnej: bez chmury, Spoolmana i dodatkowych stron.

*English: an OrcaSlicer 2.5.5 plugin that connects the Anycubic Kobra S1 (Rinkhals firmware, ACE Pro) to OrcaSlicer's own Device tab and filament-sync button. Local network only. The interface messages are in Polish.*

> Projekt nieoficjalny, niezwiązany z Anycubic, OrcaSlicer ani Rinkhals. Sprawdzany na jednej drukarce. Używasz na własną odpowiedzialność.

## Co robi

- **Synchronizacja filamentów:** przycisk Orki pobiera szpule z ACE i ustawia pasujące profile w projekcie. Gdy nic nie pasuje, pyta raz i zapamiętuje wybór.
- **Własne tagi RFID:** kod na naklejce wskazuje Twój profil (opis niżej).
- **Zakładka Urządzenie:** kamera, światło, temperatury, wentylatory, ruch osi, ładowanie i wyładowanie filamentu, suszenie w ACE, automatyczne uzupełnianie, podgląd modelu, wartość K na slotach.
- **Druk:** wysyłanie z przypisaniem slotów ACE, start, pauza, stop, przełącznik poziomowania i filmu poklatkowego.
- **Powiadomienia:** koniec druku i suszenia, błąd suszenia, kończący się filament, przyczyna wstrzymania druku.

## Stan testów na drukarce

| Sprawdzone | Jeszcze niesprawdzone |
|---|---|
| synchronizacja 4 slotów, własny tag RFID | pełny druk do końca, druk dwukolorowy |
| kamera, światło, temperatury, wentylatory | film poklatkowy, powiadomienia |
| ładowanie i wyładowanie, start i stop suszenia | tryby prędkości, automatyczne uzupełnianie |
| wysłanie, start i stop druku, podgląd modelu, K na slotach | kalibracja, ruch osi, pełny cykl suszenia |

## Wymagania

- OrcaSlicer 2.5.5
- Anycubic Kobra S1 z Rinkhals (sprawdzane na `20261214_01_test`) i włączonym LAN Mode
- ACE Pro

## Instalacja

1. W oknie wtyczek OrcaSlicera zainstaluj plik `kobra_s1_edition.py` i włącz wtyczkę.
2. W ustawieniach drukarki wpisz jej adres IP.
3. Ustawienia drukarki → Podstawowe informacje → Zaawansowane → **Agent drukarki** → „Anycubic Kobra S1 (Rinkhals)”. Zapisz profil.
4. Uruchom Orkę ponownie i zgódź się na połączenie z drukarką.

## Które profile widzi wtyczka

- profile z nazwą zakończoną na `@Kobra S1 0.4 HS` (własne profile autora dla dyszy 0.4; w Orce ich nie ma, trzeba je zapisać pod taką nazwą),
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

`rinkhals/kobra.py.diff` zmienia plik `kobra.py` z Rinkhals `20261214_01_test`:

- po zatrzymaniu druku następny wydruk nie jest odrzucany z kodem 10101,
- działa przełącznik poziomowania z okna druku,
- stan światła jest odczytywany z drukarki, także gdy zmienisz go na jej ekranie.

Bez poprawki wtyczka działa, ale bez tych trzech rzeczy. Zrób kopię oryginalnego pliku. Aktualizacja Rinkhals nadpisze zmianę. Nie stosuj jej na innej wersji bez sprawdzenia.

## Znane ograniczenia

- Lista filamentów i wilgotność w oknie suszenia pochodzą z Orki i nie da się ich zmienić z wtyczki.
- Wartość K na slotach jest tylko informacją; druk bierze ją z profilu filamentu.
- Film poklatkowy zostaje w pamięci drukarki; na pendrive eksportuje się go z jej ekranu.

## Podziękowania

[Rinkhals](https://github.com/rinkhals-community/Rinkhals), [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer), [ACE-RFID](https://github.com/DnG-Crafts/ACE-RFID).
