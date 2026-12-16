"""Acrescenta o campus, ainda nulo, e atribui ao Campus Salinas os registros existentes.

A relação automática dos docentes da aula passa a ser o model `AllocationTeacher` sem recriar a tabela:
o estado ganha o model com a mesma tabela, as mesmas colunas e a mesma unicidade, e o banco não muda.
"""

import django.db.models.deletion
from django.db import migrations, models

from tenancy.backfill import fill_tenant


class Migration(migrations.Migration):

    dependencies = [
        ('schedule', '0001_initial'),
        ('tenancy', '0002_salinas'),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name='AllocationTeacher',
                    fields=[
                        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                        ('allocation', models.ForeignKey(
                            on_delete=django.db.models.deletion.CASCADE, to='schedule.allocation', verbose_name='aula',
                        )),
                        ('teacher', models.ForeignKey(
                            on_delete=django.db.models.deletion.CASCADE, to='schedule.teacher', verbose_name='docente',
                        )),
                    ],
                    options={
                        'verbose_name': 'docente da aula',
                        'verbose_name_plural': 'docentes das aulas',
                        'db_table': 'schedule_allocation_teachers',
                        'constraints': [
                            models.UniqueConstraint(
                                fields=('allocation', 'teacher'),
                                name='schedule_allocation_teac_allocation_id_teacher_id_2917948b_uniq',
                            ),
                        ],
                    },
                ),
                migrations.AlterField(
                    model_name='allocation',
                    name='teachers',
                    field=models.ManyToManyField(
                        blank=True, related_name='allocations', through='schedule.AllocationTeacher',
                        to='schedule.teacher', verbose_name='docentes',
                    ),
                ),
            ],
        ),
        migrations.AddField(
            model_name='semester',
            name='tenant',
            field=models.ForeignKey(
                editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        migrations.AddField(
            model_name='space',
            name='tenant',
            field=models.ForeignKey(
                editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        migrations.AddField(
            model_name='spacename',
            name='tenant',
            field=models.ForeignKey(
                editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        migrations.AddField(
            model_name='teacher',
            name='tenant',
            field=models.ForeignKey(
                editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        migrations.AddField(
            model_name='course',
            name='tenant',
            field=models.ForeignKey(
                editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        migrations.AddField(
            model_name='subject',
            name='tenant',
            field=models.ForeignKey(
                editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        migrations.AddField(
            model_name='classgroup',
            name='tenant',
            field=models.ForeignKey(
                editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        migrations.AddField(
            model_name='timeslot',
            name='tenant',
            field=models.ForeignKey(
                editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        migrations.AddField(
            model_name='allocation',
            name='tenant',
            field=models.ForeignKey(
                editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        migrations.AddField(
            model_name='allocationteacher',
            name='tenant',
            field=models.ForeignKey(
                editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        migrations.AddField(
            model_name='classoffering',
            name='tenant',
            field=models.ForeignKey(
                editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        migrations.AddField(
            model_name='teachingassignment',
            name='tenant',
            field=models.ForeignKey(
                editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        migrations.AddField(
            model_name='allocationexception',
            name='tenant',
            field=models.ForeignKey(
                editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        migrations.AddField(
            model_name='spacedecision',
            name='tenant',
            field=models.ForeignKey(
                editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+',
                to='tenancy.tenant', verbose_name='campus',
            ),
        ),
        fill_tenant('schedule', 'Semester', 'Space', 'SpaceName', 'Teacher', 'Course', 'Subject', 'ClassGroup', 'TimeSlot', 'Allocation', 'AllocationTeacher', 'ClassOffering', 'TeachingAssignment', 'AllocationException', 'SpaceDecision'),
    ]
