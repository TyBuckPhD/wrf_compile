! Exercise the WRF output library without starting the model. Write Zarr
! first, then reuse a handle for NetCDF to check time-axis isolation.
program history_io
  implicit none
#include "wrf_io_flags.h"
  integer, parameter :: n = 102
  integer, parameter :: lo(3) = [1,1,1], hi(3) = [n,n,1]
  character(19), parameter :: dates(2) = ['2024-02-29_23:50:00', '2024-03-01_00:00:00']
  character(16), parameter :: dims(3) = [character(16) :: 'west_east','south_north','']
  character(255) :: path
  integer :: handle, status, frame, comm, iocomm

  comm = 0
  iocomm = 0
  status = 0
  call ext_ncd_ioinit('', status)
  call check('init')
  call get_command_argument(1, path, status=status)
  call check('output directory')
  if (path(1:1) /= '/' .or. len_trim(path) + 40 > len(path)) error stop 'Supply a short absolute scratch directory'
  call write_history('file://'//trim(path)//'/d02.zarr#mode=nczarr,file')
  call write_history(trim(path)//'/history.nc')
  call ext_ncd_ioexit(status)
  call check('exit')
contains
  subroutine write_history(filename)
    character(*), intent(in) :: filename
    character(255) :: target
    target = filename
    call ext_ncd_open_for_write_begin(target,comm,iocomm,'',handle,status)
    call check('open')
    call fields(1)
    call ext_ncd_open_for_write_commit(handle,status)
    call check('commit')
    do frame=1,size(dates)
       call fields(frame)
    end do
    call ext_ncd_ioclose(handle,status)
    call check('close')
  end subroutine

  subroutine fields(t)
    integer, intent(in) :: t
    integer :: i, j, raw(n,n)
    real :: temp(n,n)
    do j=1,n
       do i=1,n
          temp(i,j) = 270.0 + t + (i+2*j)/16.0
       end do
    end do
    ! WRF's external API passes both real and integer arrays as raw words.
    raw = reshape(transfer(temp,[0]),shape(raw))
    call field(t,'T2',raw,WRF_REAL)
    raw = mod(int(temp),4)
    call field(t,'STORM_RISK',raw,WRF_INTEGER)
  end subroutine

  subroutine field(t,name,raw,kind)
    integer, intent(in) :: t, kind
    character(*), intent(in) :: name
    integer :: raw(n,n)
    call ext_ncd_write_field(handle,dates(t),name,raw,kind,comm,iocomm,0,'XY','',dims,lo,hi,lo,hi,lo,hi,status)
    call check(name)
  end subroutine

  subroutine check(stage)
    character(*), intent(in) :: stage
    if (status /= 0) then
       print *, stage, status
       error stop 'WRF history I/O failed'
    end if
  end subroutine
end program

subroutine wrf_debug(level,message)
  implicit none
  integer :: level
  character(*) :: message
  print *, level, trim(message)
end subroutine
