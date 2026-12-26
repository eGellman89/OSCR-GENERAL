from PySide6.QtCore import QItemSelectionModel, QModelIndex, QSignalBlocker, Qt
from PySide6.QtWidgets import QAbstractItemView, QApplication, QFrame, QTableView, QTreeView

from OSCR import TREE_HEADER

from .config import OSCRSettings
from .datamodels import TreeItem, TreeModel, tree_label, tree_path
from .textedit import format_damage_tree_data, format_heal_tree_data
from .theme import AppTheme
from .translation import tr
from .widgetbuilder import RCONTENT, RFIXED, SMINMIN, SMPIXEL


class AnalysisTables():
    """
    Manages Overview and Analysis tab tables.
    """
    def __init__(self, theme: AppTheme, settings: OSCRSettings):
        self._theme: AppTheme = theme
        self._settings: OSCRSettings = settings

        self.overview_table: QTableView
        self.overview_table_frame: QFrame
        self.damage_out_table: QTreeView
        self.damage_in_table: QTreeView
        self.heal_out_table: QTreeView
        self.heal_in_table: QTreeView
        self.grouping = ''
        self.interval: tuple[float, float] | None = None

    def get_analysis_table(self, index: int) -> QTreeView:
        """
        Returns analysis table by index (counted from left to right in the UI).

        Parameters:
        - :param index: index referring to the table
        """
        match index:
            case 0:
                return self.damage_out_table
            case 1:
                return self.damage_in_table
            case 2:
                return self.heal_out_table
            case 3:
                return self.heal_in_table

    def refresh_overview(self, include_all: bool = False):
        if include_all or self._settings.overview_sort_order == 'Descending':
            sort_order = Qt.SortOrder.AscendingOrder
        else:
            sort_order = Qt.SortOrder.DescendingOrder
        column = 0 if include_all else self._settings.overview_sort_column
        self.overview_table.sortByColumn(column, sort_order)
        self.overview_table.resizeColumnsToContents()

    def _expanded_paths(self, table: QTreeView, parent=QModelIndex()):
        model = table.model()
        for row in range(model.rowCount(parent)):
            index = model.index(row, 0, parent)
            if table.isExpanded(index):
                yield tree_path(index.internalPointer())
                yield from self._expanded_paths(table, index)

    def refresh_analysis(self, tab: int, root: TreeItem, same_grouping: bool):
        """Preserve expanded actors and sort order when the view changes."""
        table = self.get_analysis_table(tab)
        model: TreeModel = table.model()
        first_display = model._root is None
        expanded = [path for path in self._expanded_paths(table)
                    if same_grouping or len(path) <= 2]
        selected = []
        current = table.currentIndex()
        current_path = tree_path(current.internalPointer()) if same_grouping and current.isValid() else None
        current_col = current.column()
        if same_grouping:
            for row, columns in self._selected_rows(table).items():
                selected.append((tree_path(row), columns, 0 in columns))
        header = list(tr(root.data))
        if self.interval is not None:
            header[19 if tab < 2 else 11] = tr('Selected Time')
        elif tab >= 2:
            header[11] = tr('Log Duration')
        model.header_data = tuple(header)
        with QSignalBlocker(table):
            model.set_data(root)
            header_view = table.header()
            # Keep the optional metrics next to Total Damage while preserving
            # the canonical column indices for settings and clipboard actions.
            for column in range(len(TREE_HEADER), len(header)):
                header_view.moveSection(header_view.visualIndex(column), 3 + column - len(TREE_HEADER))
            if first_display or not 0 <= header_view.sortIndicatorSection() < len(header):
                table.sortByColumn(1, Qt.SortOrder.AscendingOrder)
            else:
                model.sort(table.header().sortIndicatorSection(), table.header().sortIndicatorOrder())
            if model._player.child_count:
                table.expand(model.player_index)
            elif model._npc.child_count:
                table.expand(model.index(1, 0, QModelIndex()))
            for path in expanded:
                index = model.find_path(path)
                if index.isValid():
                    table.expand(index)
            selection = table.selectionModel()
            flags = QItemSelectionModel.SelectionFlag
            for path, columns, whole_row in selected:
                index = model.find_path(path)
                if not index.isValid():
                    continue
                if whole_row:
                    selection.select(index, flags.Select | flags.Rows)
                else:
                    for column in columns:
                        if column < len(header):
                            selection.select(index.siblingAtColumn(column), flags.Select)
            if current_path:
                index = model.find_path(current_path)
                if index.isValid():
                    column = current_col if current_col < len(header) else 0
                    selection.setCurrentIndex(index.siblingAtColumn(column), flags.NoUpdate)
        self.resize_tree_table(table)

    def update_shown_damage_columns(self):
        """
        Hides / shows columns of the dmg analysis tables according to the current settings.
        """
        for i, state in enumerate(self._settings.dmg_columns):
            if state:
                self.damage_out_table.showColumn(i + 1)
                self.damage_in_table.showColumn(i + 1)
            else:
                self.damage_out_table.hideColumn(i + 1)
                self.damage_in_table.hideColumn(i + 1)

    def update_shown_heal_columns(self):
        """
        Hides / shows columns of the heal analysis tables according to the current settings.
        """
        for i, state in enumerate(self._settings.heal_columns):
            if state:
                self.heal_out_table.showColumn(i + 1)
                self.heal_in_table.showColumn(i + 1)
            else:
                self.heal_out_table.hideColumn(i + 1)
                self.heal_in_table.hideColumn(i + 1)

    def expand_overview_table(self):
        """
        Shows the overview table
        """
        self.overview_table_frame.show()

    def collapse_overview_table(self):
        """
        Hides the overview table
        """
        self.overview_table_frame.hide()

    def resize_tree_table(self, tree: QTreeView):
        """
        Resizes the columns of the given tree table to fit its contents

        Parameters:
        - :param tree: QTreeView -> tree to be resized
        """
        for col in range(tree.header().count()):
            width = max(tree.sizeHintForColumn(col), tree.header().sectionSizeHint(col)) + 5
            tree.header().resizeSection(col, width)

    def create_analysis_table(self, widget) -> QTreeView:
        """
        Creates and returns a QTreeView, styled according to widget.

        Parameters:
        - :param parent: parent of the table
        - :param widget: style key for the table

        :return: configured QTreeView
        """
        table = QTreeView()
        table.setStyleSheet(self._theme.get_style_class('QTreeView', widget))
        table.setSizePolicy(SMINMIN)
        table.setAlternatingRowColors(True)
        table.setHorizontalScrollMode(SMPIXEL)
        table.setVerticalScrollMode(SMPIXEL)
        table.setSortingEnabled(True)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        table.header().setStyleSheet(
            self._theme.get_style_class('QHeaderView', 'tree_table_header'))
        table.header().setSectionResizeMode(RFIXED)
        table.header().setMinimumSectionSize(1)
        table.header().setSectionsClickable(True)
        table.header().setStretchLastSection(False)
        table.header().setSortIndicatorShown(False)
        table.expanded.connect(lambda: self.resize_tree_table(table))
        table.collapsed.connect(lambda: self.resize_tree_table(table))
        return table

    def style_table(self, table: QTableView, style_override: dict = {}, single_row_selection=False):
        """
        Styles the given table.

        Parameters:
        - :param table: table to be styled
        - :param style_override: style override for table
        - :param single_row_selection: True when only one row should be selectable at once
        """
        table.setAlternatingRowColors(self._theme.opt.table_alternate)
        table.setShowGrid(self._theme.opt.table_gridline)
        table.setSortingEnabled(True)
        table.setWordWrap(False)
        table.setStyleSheet(self._theme.get_style_class('QTableView', 'table', style_override))
        table.setHorizontalScrollMode(SMPIXEL)
        table.setVerticalScrollMode(SMPIXEL)
        table.horizontalHeader().setStyleSheet(
            self._theme.get_style_class('QHeaderView', 'table_header'))
        table.verticalHeader().setStyleSheet(
            self._theme.get_style_class('QHeaderView', 'table_index'))
        table.verticalHeader().setMinimumHeight(1)
        table.verticalHeader().setDefaultSectionSize(1)
        table.resizeColumnsToContents()
        table.resizeRowsToContents()
        table.horizontalHeader().setSortIndicatorShown(False)
        table.horizontalHeader().setSectionResizeMode(RFIXED)
        table.verticalHeader().setSectionResizeMode(RCONTENT)
        table.setSizePolicy(SMINMIN)
        if single_row_selection:
            table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)

    def _copy_context(self, analysis_tab: int) -> str:
        title = tr(('Damage Out', 'Damage Taken', 'Heals Out', 'Heals In'))[analysis_tab]
        if self.interval is None:
            scope = tr('Full fight')
        else:
            start, end = self.interval
            scope = f'{start:.1f}–{end:.1f} s ({end - start:.1f} s)'
        return f'{{ OSCR }} {title} · {self.grouping} · {scope}'

    @staticmethod
    def _selected_rows(table: QTreeView) -> dict[TreeItem, list[int]]:
        # Row numbers repeat under different parents, and names repeat across owners.
        rows = {}
        for index in table.selectedIndexes():
            rows.setdefault(index.internalPointer(), []).append(index.column())
        for columns in rows.values():
            columns.sort(key=table.header().visualIndex)
        return rows

    def copy_analysis_table(self, analysis_tab: int):
        """Copy raw cells for spreadsheets, marking partial-fight data explicitly."""
        rows = self._selected_rows(self.get_analysis_table(analysis_tab))
        if not rows:
            return
        output = [self._copy_context(analysis_tab)] if self.interval is not None else []
        for item, columns in rows.items():
            output.append('\t'.join(
                tree_label(item) if col == 0 else (
                    '' if item.get_data(col) is None else str(item.get_data(col))) for col in columns))
        QApplication.clipboard().setText('\n'.join(output))

    def copy_analysis_data(self, analysis_tab: int, copy_mode: str):
        """Copy from the currently displayed projection, including its time basis."""
        table = self.get_analysis_table(analysis_tab)
        model: TreeModel = table.model()
        if model._root is None:
            return
        context = self._copy_context(analysis_tab)
        if copy_mode == tr('Selection'):
            rows = self._selected_rows(table)
            if not rows:
                return
            format_value = format_damage_tree_data if analysis_tab < 2 else format_heal_tree_data
            output = [context]
            for item, columns in rows.items():
                cells = [f'[{model.header_data[col]}] {format_value(item.get_data(col), col)}'
                         for col in columns if col and item.get_data(col) != '']
                output.append(f"`{tree_label(item)}` " + ' | '.join(cells))
            text = '\n'.join(output)
        elif copy_mode in (tr('Global Max One Hit'), tr('Max One Hit')):
            if copy_mode == tr('Global Max One Hit'):
                item = model._player
            else:
                selection = table.selectedIndexes()
                if not selection:
                    return
                item = selection[0].internalPointer()
            column = 4 if analysis_tab < 2 else 7
            while item.child_count:
                item = max(item._children, key=lambda child: child.get_data(column))
            if item.get_data(column) == '':
                return
            text = (f'{context} · {model.header_data[column]} {item.get_data(column):,.2f} '
                    f'(`{tree_label(item)}`)')
        elif copy_mode in (tr('Magnitude'), tr('Magnitude / s')):
            column = 2 if copy_mode == tr('Magnitude') else 1
            players = sorted(
                model._player._children, key=lambda item: item.get_data(column), reverse=True)
            if not players:
                return
            values = ' | '.join(f'`{tree_label(p)}` {p.get_data(column):,.2f}' for p in players)
            text = f'{context} · {model.header_data[column]} · {values}'
        else:
            return
        QApplication.clipboard().setText(text)
