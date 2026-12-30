# Instalacja

[English](INSTALL.md) | **Polski**

Instrukcja odtwarza całą konfigurację: OrcaSlicer 2.5.5 na Windows, Anycubic Kobra S1 z Rinkhals `20261214_01_test`, ACE Pro, dysza 0.4.

Wszędzie, gdzie jest `ADRES_IP`, wpisz adres swojej drukarki (widać go na jej ekranie, w ustawieniach sieci).

## Szybka instalacja (zalecana)

**Zanim zaczniesz:** na drukarce działa [Rinkhals](https://github.com/rinkhals-community/Rinkhals) z włączonym **LAN Mode**, a w Orce jest dodana drukarka **Anycubic Kobra S1** (dysza 0.4). Profile są na niej oparte.

1. Zamknij Orkę.
2. Na stronie repozytorium: **Code → Download ZIP**. Rozpakuj cały plik.
3. W rozpakowanym folderze kliknij dwa razy **`Install.cmd`** i wpisz `ADRES_IP`.
4. Uruchom Orkę, pozwól wtyczce połączyć się z drukarką i wybierz **Anycubic Kobra S1 0.4 FlowTech**.
5. Przejdź [listę kontrolną](#6-sprawdzenie).

**Windows może pokazać ostrzeżenie**, bo plik pochodzi z internetu i nie jest podpisany. Wybierz **Więcej informacji → Uruchom mimo to**. Skrypt możesz najpierw przeczytać: `install.ps1` to zwykły tekst.

Co robi instalator:

- zapisuje kopię ustawień i profili w `%APPDATA%\OrcaSlicer-KobraS1-backup`,
- wgrywa i włącza wtyczkę; o zgody dla niej Orka nadal pyta sama,
- dodaje profile i wpisuje adres drukarki; **istniejących profili o tej samej nazwie nie zmienia**,
- wgrywa plik okna suszenia; tylko do tego Windows prosi o zgodę administratora,
- na końcu proponuje opcjonalną poprawkę drukarki. Sprawdza wersję Rinkhals i nic nie zmienia, jeśli się nie zgadza.

Możesz go uruchomić ponownie w każdej chwili, np. żeby zaktualizować wtyczkę. Aby później wgrać samą poprawkę drukarki, otwórz PowerShell w rozpakowanym folderze:

```powershell
.\Install.cmd -PrinterFix
```

---

# Instalacja ręczna

Tej części nie potrzebujesz, jeśli użyto instalatora.

**Kolejność ma znaczenie:** najpierw wtyczka, potem profile, bo profil drukarki wskazuje agenta z wtyczki.

## 0. Zanim zaczniesz

1. Pobierz repozytorium: zielony przycisk **Code → Download ZIP**, potem rozpakuj.
2. Zrób kopię folderu ustawień Orki `%APPDATA%\OrcaSlicer`.
3. Na drukarce musi działać [Rinkhals](https://github.com/rinkhals-community/Rinkhals) i włączony **LAN Mode**.
4. Sprawdź połączenie: strona `http://ADRES_IP:7125/server/info` powinna pokazać tekst z danymi, a nie błąd.

## 1. Wtyczka

1. OrcaSlicer → okno **Wtyczki** (Plugins) → instalacja z pliku → `kobra_s1_edition.py`. Nie zmieniaj nazwy pliku: Orka wiąże z nią ustawienia wtyczki.
2. Włącz wtyczkę.
3. Zamknij Orkę i uruchom ją ponownie.

## 2. Plik dla okna suszenia

Bez niego przycisk suszenia w Orce nie wysyła polecenia. Otwórz PowerShell **jako administrator** w rozpakowanym folderze:

```powershell
Copy-Item "orca-drying\Anycubic Kobra S1.json" "C:\Program Files\OrcaSlicer\resources\printers\"
```

Aktualizacja Orki może usunąć ten plik. Gdy suszenie przestanie działać, skopiuj go jeszcze raz.

## 3. Profile

W Orce: **Plik → Importuj → Importuj konfiguracje** (Import Configs). Możesz zaznaczyć wiele plików naraz. Importuj w tej kolejności:

| Folder | Co zawiera |
|---|---|
| `profiles/printer` | Kobra S1 z dyszą FlowTech 0.4, agent wtyczki, podgląd 300x300 |
| `profiles/filaments` | 29 profili `@Kobra S1 0.4 HS` oraz Professional Lab PETG-CF i Rosa3D Starter |
| `profiles/process` | 9 profili druku przeniesionych z Anycubic Slicer Next |
| `profiles/drying` | 8 profili `ACE … suszenie` |

- Gdy Orka zapyta o zastąpienie profilu o tej samej nazwie, zgódź się tylko wtedy, gdy nie masz w nim własnych zmian.
- Profile `ACE … suszenie` tylko odblokowują okno suszenia i ustawiają limit 55°C dla ACE Pro. Nie drukuje się nimi, dlatego Orka nie pokazuje ich na liście filamentów.
- Masz inną dyszę niż FlowTech ze stali hartowanej? Sprawdź jej typ i temperatury przed drukiem.

## 4. Połączenie z drukarką

1. Wybierz drukarkę **Anycubic Kobra S1 0.4 FlowTech**.
2. W ustawieniach połączenia wpisz `ADRES_IP` (w repozytorium celowo go nie ma).
3. Ustawienia drukarki → Podstawowe informacje → Zaawansowane → **Agent drukarki** powinien pokazywać „Anycubic Kobra S1 (Rinkhals)”. Jeśli nie, wybierz go.
4. Zapisz profil, uruchom Orkę ponownie i zgódź się, gdy wtyczka poprosi o połączenie z drukarką.

## 5. Poprawka Rinkhals (opcjonalna)

Naprawia błąd 10101 po zatrzymaniu druku, włącza przełącznik poziomowania z Orki i pokazuje prawdziwy stan światła.

> **Tylko dla Rinkhals `20261214_01_test`.** Na innej wersji nie wgrywaj gotowego `kobra.py`. Zmiany są opisane w `rinkhals/kobra.py.diff` i trzeba je przenieść osobno.

Rób to, gdy drukarka nic nie drukuje. SSH zapyta o hasło drukarki (jest w dokumentacji Rinkhals).

**Sprawdź, czy masz tę samą wersję pliku:**

```powershell
ssh root@ADRES_IP "md5sum /useremain/rinkhals/20261214_01_test/home/rinkhals/apps/40-moonraker/kobra.py"
```

Wynik musi być równy `cbc0b9c021d046ba1c090acd868934cc` (oryginał). `c77cf9e965303032680c6f5749e6e7a2` oznacza, że poprawka już jest. Przy każdym innym wyniku przerwij.

**Zrób kopię na drukarce:**

```powershell
ssh root@ADRES_IP "cp /useremain/rinkhals/20261214_01_test/home/rinkhals/apps/40-moonraker/kobra.py /useremain/rinkhals/20261214_01_test/home/rinkhals/apps/40-moonraker/kobra.py.oryginal && sync"
```

**Wgraj poprawiony plik** (z rozpakowanego folderu):

```powershell
scp -O rinkhals\kobra.py root@ADRES_IP:/useremain/rinkhals/20261214_01_test/home/rinkhals/apps/40-moonraker/kobra.py
```

**Zapisz i sprawdź:**

```powershell
ssh root@ADRES_IP "sync; md5sum /useremain/rinkhals/20261214_01_test/home/rinkhals/apps/40-moonraker/kobra.py"
```

Wynik ma być `c77cf9e965303032680c6f5749e6e7a2`. Dopiero wtedy wyłącz i włącz drukarkę.

**Powrót do oryginału:**

```powershell
ssh root@ADRES_IP "cp /useremain/rinkhals/20261214_01_test/home/rinkhals/apps/40-moonraker/kobra.py.oryginal /useremain/rinkhals/20261214_01_test/home/rinkhals/apps/40-moonraker/kobra.py && sync"
```

Potem wyłącz i włącz drukarkę. Aktualizacja Rinkhals nadpisuje poprawkę.

## 6. Sprawdzenie

- [ ] zakładka **Urządzenie** pokazuje temperatury, 4 sloty ACE i obraz z kamery,
- [ ] przycisk lampy włącza i gasi światło,
- [ ] przycisk synchronizacji filamentów ustawia profile `… @Kobra S1 0.4 HS`,
- [ ] okno suszenia ma aktywny przycisk **Rozpocznij**,
- [ ] po poprawce Rinkhals: druk zatrzymany w Orce i zaraz wysłany ponownie rusza bez błędu 10101.

## 7. Własne tagi RFID

Opis pól jest w [README](README.pl.md#własne-tagi-rfid). Gotowe kody dla dołączonych profili:

| Profil | SKU | Type |
|---|---|---|
| Rosa3D Starter | `KS-ROSA3DSTARTER` | `PLA` |
| Professional Lab PETG-CF | `KS-PROFESSIONAL` | `PETG` |

## Gdy coś nie działa

| Objaw | Co zrobić |
|---|---|
| Instalator pisze, że brakuje pliku | rozpakuj cały plik ZIP i uruchom `Install.cmd` z rozpakowanego folderu |
| Instalator nie zmienił profilu | profil o tej nazwie już był; usuń go w Orce i uruchom instalator ponownie |
| Brak agenta na liście | sprawdź, czy wtyczka jest włączona, i uruchom Orkę ponownie |
| Pusta zakładka Urządzenie | sprawdź `ADRES_IP`, LAN Mode i stronę z kroku 0 |
| Synchronizacja prosi o wybór profilu | wybierz go raz w projekcie, wtyczka zapamięta |
| Błąd 10101 po zatrzymaniu druku | wyłącz i włącz drukarkę; na stałe pomaga krok 5 |
| „Rozpocznij” w suszeniu jest szare | zaimportuj `profiles/drying` |
| Suszenie klika się, ale ACE nie rusza | powtórz krok 2 |
| Brak podglądu modelu podczas druku | potnij model ponownie na profilu z kroku 3 |

## Odinstalowanie

Wyłącz i usuń wtyczkę w oknie Wtyczki, w profilu drukarki przywróć poprzedniego agenta, usuń plik z kroku 2 i przywróć oryginalny `kobra.py` z kroku 5.
