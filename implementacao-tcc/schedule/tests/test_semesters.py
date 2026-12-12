"""Semestres e faixas de horário cadastrados pela tela de Semestres, sem planilha."""

from datetime import date, time

from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse

from accounts import permissions
from audit import catalog
from audit.models import AuditLog
from config.testing import IsolatedCasesMixin
from schedule.models import Allocation, ClassGroup, Course, Semester, Space, Stage, TimeSlot, Weekday
from schedule.tests.test_occurrence_cancel import user_with
from schedule.tests.test_timetable import allocate

GRID = reverse('space_allocation_grid')
SLOTS = [(time(7, 0), time(7, 50)), (time(7, 50), time(8, 40)), (time(8, 40), time(9, 30))]


class SemesterTestCase(IsolatedCasesMixin, TestCase):
    def setUp(self):
        self.semester = Semester.objects.register('2027/1', date(2027, 2, 1), date(2027, 6, 30))
        for start, end in SLOTS:
            self.semester.add_slot(start, end)
        course, _ = Course.objects.resolve('AGROPECUÁRIA', stage=Stage.SECONDARY)
        self.group, _ = ClassGroup.objects.resolve(course, '1º ANO A')

    def with_lesson(self):
        lesson = allocate(self.semester, self.group, 'Biologia', Weekday.MONDAY, time(7, 0), time(7, 50), 'Sala 1', ['Ana'])
        Allocation.objects.filter(pk=lesson.pk).update(valid_from=date(2027, 3, 1))
        return lesson

    def slot(self, start):
        return self.semester.time_slots.get(start_time=start)


class SemesterModelTests(SemesterTestCase):
    def test_register_slots_copy_and_delete(self):
        with self.case('cria, copia as faixas de outro semestre e audita'):
            self.assertEqual(self.semester.slot_list(), SLOTS)
            copy = Semester.objects.register('2027/2', date(2027, 8, 2), date(2027, 12, 17), copy_from=self.semester)
            self.assertEqual(copy.slot_list(), SLOTS)
            self.assertEqual(list(Semester.objects.with_slots()), [copy, self.semester])
            log = AuditLog.objects.get(action=catalog.CREATE, resource=catalog.SEMESTER, resource_id=copy.pk)
            self.assertEqual(log.new_values['faixas'], ['07:00-07:50', '07:50-08:40', '08:40-09:30'])
        with self.case('recusa faixa sobreposta ou invertida'):
            for start, end, code in ((time(7, 30), time(8, 0), 'overlap'), (time(10, 0), time(9, 40), 'invalid_range')):
                with self.subTest(code=code), self.assertRaises(ValidationError) as caught:
                    self.semester.add_slot(start, end)
                self.assertEqual(caught.exception.error_dict['end_time'][0].code, code)
            self.assertEqual(self.semester.slot_list(), SLOTS)
        with self.case('sem aulas, faixas e semestre mudam e são excluídos'):
            self.slot(time(8, 40)).change_times(time(8, 40), time(9, 20))
            self.slot(time(7, 0)).delete_slot()
            self.assertEqual(self.semester.slot_list(), [SLOTS[1], (time(8, 40), time(9, 20))])
            self.semester.update_details('2028/1', date(2028, 2, 1), date(2028, 6, 30))
            self.semester.delete_semester()
            self.assertFalse(Semester.objects.exists())
            self.assertFalse(TimeSlot.objects.exists())

    def test_lessons_protect_code_period_slot_and_deletion(self):
        self.with_lesson()
        for field, code, start in (('code', '2027/2', date(2027, 2, 1)), ('end_date', '2027/1', date(2027, 3, 2))):
            with self.subTest(field=field), self.assertRaises(ValidationError) as caught:
                self.semester.update_details(code, start, date(2027, 6, 30))
            self.assertIn(field, caught.exception.error_dict)
        for change in (lambda: self.slot(time(7, 0)).change_times(time(7, 0), time(7, 40)), lambda: self.slot(time(7, 0)).delete_slot()):
            with self.assertRaises(ValidationError):
                change()
        with self.assertRaises(ValidationError):
            self.semester.delete_semester()
        self.semester.refresh_from_db()
        self.assertEqual((self.semester.code, self.semester.start_date, self.semester.slot_list()), ('2027/1', date(2027, 2, 1), SLOTS))
        self.semester.update_details('2027/1', date(2027, 1, 25), date(2027, 7, 2))
        self.slot(time(8, 40)).change_times(time(8, 40), time(9, 20))


class SemesterScreenTests(SemesterTestCase):
    def setUp(self):
        super().setUp()
        self.manager = user_with(
            'coord@ifnmg.edu.br', 'coord', permissions.SPACE_ALLOCATION_VIEW, permissions.SPACE_ALLOCATION_CREATE_RECURRENCE,
            permissions.SEMESTER_CREATE, permissions.SEMESTER_EDIT, permissions.SEMESTER_DELETE,
        )
        self.viewer = user_with('ver@ifnmg.edu.br', 'ver', permissions.SPACE_ALLOCATION_VIEW)
        self.client.force_login(self.manager)

    def test_new_semester_page_and_its_grid(self):
        with self.case('lista e novo semestre com a cópia das faixas já escolhida'):
            self.assertContains(self.client.get(reverse('semesters_list')), '2027/1')
            form = self.client.get(reverse('semesters_create')).context['form']
            self.assertEqual(form.fields['origem'].initial, self.semester)
        with self.case('criar abre a página do semestre, e a faixa nova aparece na grade'):
            response = self.client.post(reverse('semesters_create'), {
                'code': '2027/2', 'start_date': '2027-08-02', 'end_date': '2027-12-17', 'origem': self.semester.pk,
            })
            created = Semester.objects.get(code='2027/2')
            detail = reverse('semesters_detail', args=[created.pk])
            self.assertRedirects(response, detail, fetch_redirect_response=False)
            self.client.post(reverse('semesters_slot_create', args=[created.pk]), {'start_time': '09:30', 'end_time': '10:20'})
            self.assertEqual(len(created.slot_list()), 4)
            page = self.client.get(detail)
            self.assertContains(page, '09:30')
            self.assertContains(page, 'Abrir na grade')
            Space.objects.register('Sala 9')
            grid = self.client.get(f'{GRID}?semestre=2027/2&semana=2027-08-02')
            self.assertContains(grid, '09:30')
            self.assertContains(grid, 'timetable-add')
        with self.case('criar copiando as aulas e ver a grade da turma'):
            lesson = self.with_lesson()
            response = self.client.post(reverse('semesters_create'), {
                'code': '2028/1', 'start_date': '2028-02-07', 'end_date': '2028-06-30',
                'origem': self.semester.pk, 'copiar_aulas': 'on',
            }, follow=True)
            self.assertContains(response, '1 aula copiada')
            copied = Allocation.objects.get(semester__code='2028/1')
            self.assertEqual(
                (copied.class_group, copied.subject, copied.space, copied.weekday, copied.valid_from, list(copied.teachers.all())),
                (lesson.class_group, lesson.subject, lesson.space, lesson.weekday, None, list(lesson.teachers.all())),
            )
            grid = self.client.get(f'{GRID}?semestre=2028/1&por=turma&turma={self.group.pk}&semana=2028-02-07')
            self.assertContains(grid, f'da turma {self.group}')
            self.assertContains(grid, 'Biologia')
            self.assertContains(grid, 'Sala 1')
            self.assertContains(grid, f'turma={self.group.pk}&amp;data=')
            other = Client()
            other.force_login(user_with('sem@ifnmg.edu.br', 'sem', permissions.SPACE_ALLOCATION_VIEW, permissions.SEMESTER_CREATE))
            self.assertNotIn('copiar_aulas', other.get(reverse('semesters_create')).context['form'].fields)
        with self.case('faixa sobreposta volta com o erro no modal'):
            response = self.client.post(reverse('semesters_slot_create', args=[self.semester.pk]), {'start_time': '07:30', 'end_time': '08:00'})
            self.assertContains(response, 'se sobrepõem')

    def test_edit_delete_and_permissions(self):
        detail = reverse('semesters_detail', args=[self.semester.pk])
        delete = reverse('semesters_delete', args=[self.semester.pk])
        slot = self.slot(time(7, 0))
        with self.case('editar o período, a faixa e excluir'):
            response = self.client.post(reverse('semesters_update', args=[self.semester.pk]), {
                'code': '2027/1', 'start_date': '2027-02-01', 'end_date': '2027-07-02',
            })
            self.assertRedirects(response, reverse('semesters_list'), fetch_redirect_response=False)
            self.client.post(reverse('semesters_slot_update', args=[slot.pk]), {'start_time': '07:10', 'end_time': '07:50'})
            self.client.post(reverse('semesters_slot_delete', args=[self.slot(time(8, 40)).pk]))
            self.assertEqual(self.semester.slot_list(), [(time(7, 10), time(7, 50)), SLOTS[1]])
            self.client.post(delete)
            self.assertFalse(Semester.objects.exists())
        with self.case('com aula, a faixa e o semestre ficam sem ações de excluir'):
            self.with_lesson()
            self.assertNotContains(self.client.get(reverse('semesters_list')), delete)
            self.assertNotContains(self.client.get(detail), reverse('semesters_slot_update', args=[slot.pk]))
            self.client.post(delete)
            self.assertTrue(Semester.objects.exists())
        with self.case('sem permissão'):
            self.client.force_login(self.viewer)
            page = self.client.get(detail)
            self.assertNotContains(page, 'Adicionar faixa')
            self.assertNotContains(self.client.get(reverse('semesters_list')), 'Novo semestre')
            for url in (reverse('semesters_create'), reverse('semesters_slot_create', args=[self.semester.pk]), delete):
                with self.subTest(url=url):
                    self.assertEqual(self.client.get(url).status_code, 403)
