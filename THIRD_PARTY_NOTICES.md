# Сторонние зависимости

В автономный выпуск входят CPython 3.12 x64 (см. runtime/LICENSE.txt), компоненты Microsoft Visual C++ Redistributable x64 и библиотеки из таблицы. Тексты лицензий пакетов находятся в runtime/packages в каталогах *.dist-info. Исходники ALTON находятся в Source.zip. Для сборки используются только перечисленные пакеты без необязательных модулей обработки макета PyMuPDF и моделей ONNX.

| Пакет | Условия по данным проекта |
| --- | --- |
| PyMuPDF 2.2 | GNU AGPL 3.0 **или** коммерческая лицензия Artifex. [Страница указанной версии](https://pypi.org/project/pymupdf/2.2/), [сведения PyMuPDF](https://pymupdf.readthedocs.io/en/latest/about.html). |
| python-docx | MIT. [Текст лицензии](https://github.com/python-openxml/python-docx/blob/master/LICENSE). |
| lxml | BSD; проект отдельно описывает условия для отдельных частей и связанных библиотек. [Условия lxml](https://github.com/lxml/lxml/blob/master/LICENSE.txt). |
| fonttools | MIT; отдельные включённые компоненты имеют свои уведомления. [LICENSE](https://github.com/fonttools/fonttools/blob/main/LICENSE), [LICENSE.external](https://github.com/fonttools/fonttools/blob/main/LICENSE.external). |
| typing_extensions | PSF. [Текст лицензии](https://github.com/python/typing_extensions/blob/main/LICENSE). |

Лицензия на исходный код конвертера указана в файле [LICENSE](LICENSE): GNU AGPL версии 3. Сторонние библиотеки распространяются на собственных условиях. Эта сводка не заменяет полные тексты их лицензий и не является гарантией соответствия для любого способа распространения или использования.
