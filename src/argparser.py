import argparse
import os
import projects
import sys

def raise_unknown_command(command):
    raise Exception(f'Unknown command {command}')

def parse_upstream():
    parser = argparse.ArgumentParser(description='Run a project "upstream".')
    parser.add_argument('project',
                        metavar='project',
                        help='name of the project')
    parser.add_argument('-u', '--upstream',
                        metavar='upstream',
                        help='string specifying protolanguage and language codes to include (and their order), e.g. "tgtm: ris, sahu,syang"')
    parser.add_argument('-w', '--only-with-mel',
                        dest='only_with_mel',
                        nargs='?',
                        default=False,
                        const=True,
                        metavar='only_with_mel',
                        help='only keep sets which match a MEL')
    parser.add_argument('-t', '--recon',
                        metavar='recon',
                        help='the model of reconstruction')
    parser.add_argument('-m', '--mel',
                        metavar='mel',
                        help='name of the MEL desired')
    parser.add_argument('-z', '--fuzzy',
                        metavar='fuzzy',
                        help='name of the Fuzzy file desired')
    parser.add_argument('-p', '--preset',
                        metavar='preset',
                        help='name of the preset saying which languages to read, and from which lexicons '
                             '(PROJECT.<preset>.preset.toml)')
    parser.add_argument('-r', '--run',
                        metavar='run',
                        help='name of the run')
    return parser

def parse_compare():
    parser = argparse.ArgumentParser(description='Compare or Diff two runs')
    parser.add_argument('project',
                        metavar='project',
                        help='name of the project')
    parser.add_argument('-r1', '--run1',
                        metavar='run1',
                        help='name of the run')
    parser.add_argument('-r2', '--run2',
                        metavar='run2',
                        help='name of the run')
    return parser

def parse_new_project():
    parser = argparse.ArgumentParser(description='Make a new project')
    parser.add_argument('project')
    return parser

def parse_delete_project():
    parser = argparse.ArgumentParser(description='Delete an existing project')
    parser.add_argument('project')
    return parser

def parse_coverage():
    parser = argparse.ArgumentParser(description='Compute mel coverage')
    parser.add_argument('project')
    parser.add_argument('mel_name')
    return parser

def parse_all_glosses():
    parser = argparse.ArgumentParser(description='List and analyze all glosses in a project')
    parser.add_argument('project')
    parser.add_argument('-m', '--mel',
                        metavar='mel',
                        help='name of the MEL desired')
    return parser

command_parser = argparse.ArgumentParser(description='The Reconstruction Engine.')
command_parser.add_argument('command', help='Subcommand to run')
command_args = command_parser.parse_args(sys.argv[1:2])

parser = (parse_upstream() if command_args.command == 'upstream'
          else parse_compare() if command_args.command in 'compare diff'.split(' ')
          else parse_coverage() if command_args.command == 'coverage'
          else parse_new_project() if command_args.command == 'new-project'
          else parse_delete_project() if command_args.command == 'delete-project'
          else parse_all_glosses() if command_args.command == 'analyze-glosses'
          else raise_unknown_command(command_args.command))

args = parser.parse_args(sys.argv[2:])

if command_args.command == 'upstream' or command_args.command == 'coverage':
    args.project_path = projects.find_path(
        'projects', args.project)

if command_args.command == 'compare' or command_args.command == 'diff':
    args.project_path = projects.find_path('projects', args.project)
    args.project_path2 = projects.find_path('projects', args.project)
